from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from app.connectors.base import BaseConnector
from app.execution.operators import (
    apply_aggregate,
    apply_filter,
    apply_limit,
    apply_project,
    apply_sort,
    resolve,
)
from app.models.plan import Join, Plan, Step, split_ref
from app.models.plan import final_alias as resolve_final_alias
from app.models.results import RunMetrics, StepTrace

EventFn = Callable[[str, dict[str, Any]], None]


class ExecutionError(RuntimeError):
    pass


def _norm(value: Any) -> str:
    return "" if value is None else str(value).strip().lower()


def _split(ref: str) -> tuple[str, str]:
    alias, column = split_ref(ref)
    if not alias or not column:
        raise ExecutionError(f"Invalid column reference: {ref!r}")
    return alias, column


def _qualify(row: dict[str, Any], alias: str) -> dict[str, Any]:
    return {key if "." in key else f"{alias}.{key}": value for key, value in row.items()}


def _topological(deps: dict[str, list[str]]) -> list[str]:
    pending = {node: list(children) for node, children in deps.items()}
    done: set[str] = set()
    order: list[str] = []
    while pending:
        progressed = False
        for node, children in list(pending.items()):
            if all(child in done for child in children):
                order.append(node)
                done.add(node)
                del pending[node]
                progressed = True
        if not progressed:
            raise ExecutionError(f"Cyclic or unknown dependency among: {sorted(pending)}")
    return order


def hash_join(
    left_rows: list[dict[str, Any]],
    right_rows: list[dict[str, Any]],
    left_ref: str,
    right_ref: str,
    join_type: str,
) -> list[dict[str, Any]]:
    left_alias, left_col = _split(left_ref)
    right_alias, right_col = _split(right_ref)

    index: dict[str, list[dict[str, Any]]] = {}
    for row in right_rows:
        value, _ = resolve(row, right_col)
        index.setdefault(_norm(value), []).append(row)

    right_keys = list(right_rows[0].keys()) if right_rows else []
    out: list[dict[str, Any]] = []
    for left_row in left_rows:
        value, _ = resolve(left_row, left_col)
        matches = index.get(_norm(value), [])
        if matches:
            for match in matches:
                out.append(
                    _merge(left_row, match, left_alias, right_alias, left_col, right_col, value)
                )
        elif join_type == "left":
            out.append(
                _merge(
                    left_row,
                    None,
                    left_alias,
                    right_alias,
                    left_col,
                    right_col,
                    value,
                    right_keys,
                )
            )
    return out


def _merge(
    left_row: dict[str, Any],
    right_row: dict[str, Any] | None,
    left_alias: str,
    right_alias: str,
    left_col: str,
    right_col: str,
    left_value: Any,
    right_keys: list[str] | None = None,
) -> dict[str, Any]:
    merged = dict(_qualify(left_row, left_alias))
    if right_row is not None:
        merged.update(_qualify(right_row, right_alias))
    else:
        merged.update({f"{right_alias}.{key}": None for key in (right_keys or [])})
    # The join key is equal on both sides; expose it once, unqualified, so later
    # steps and joins can reference it without ambiguity.
    if left_col == right_col:
        merged = {key: val for key, val in merged.items() if not key.endswith("." + left_col)}
        merged[left_col] = left_value
    return merged


def apply_in_memory(step: Step, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result = apply_filter(rows, step.params.where)
    if step.op in ("aggregate", "group_by"):
        result = apply_aggregate(result, step.params.group_by, step.params.aggregations)
    elif step.select:
        result = apply_project(result, step.select)
    result = apply_sort(result, step.params.sort)
    result = apply_limit(result, step.params.limit)
    return result


class Executor:
    def __init__(
        self,
        connectors: dict[str, BaseConnector],
        on_event: EventFn | None = None,
    ) -> None:
        self.connectors = connectors
        self.on_event = on_event

    def _emit(self, event: str, payload: dict[str, Any]) -> None:
        if self.on_event:
            self.on_event(event, payload)

    def execute(
        self, plan: Plan
    ) -> tuple[dict[str, list[dict[str, Any]]], list[StepTrace], RunMetrics, str]:
        started = time.perf_counter()
        aliases: dict[str, list[dict[str, Any]]] = {}
        traces: list[StepTrace] = []
        subquery_count = 0

        nodes: dict[str, tuple[str, Any]] = {}
        deps: dict[str, list[str]] = {}
        for step in plan.steps:
            nodes[step.produces] = ("step", step)
            deps[step.produces] = list(step.depends_on)
        for join in plan.joins:
            nodes[join.produces] = ("join", join)
            deps[join.produces] = [_split(join.left)[0], _split(join.right)[0]]

        for alias in _topological(deps):
            kind, node = nodes[alias]
            if kind == "join":
                self._execute_join(node, aliases, traces)
                continue
            trace, used = self._execute_step(node, aliases)
            traces.append(trace)
            subquery_count += used

        final = resolve_final_alias(plan) or ""
        metrics = RunMetrics(
            execution_ms=(time.perf_counter() - started) * 1000,
            subquery_count=subquery_count,
            total_rows=len(aliases.get(final, [])),
            valid=True,
        )
        return aliases, traces, metrics, final

    def _execute_step(
        self, step: Step, aliases: dict[str, list[dict[str, Any]]]
    ) -> tuple[StepTrace, int]:
        trace = StepTrace(
            step_id=step.id,
            op=step.op,
            store=step.store,
            entity=step.entity,
            status="running",
        )
        self._emit("step_started", trace.model_dump())
        started = time.perf_counter()
        used = 0
        try:
            if not step.depends_on:
                connector = self.connectors.get(step.store)
                if connector is None:
                    raise ExecutionError(f"No connector for store {step.store!r}")
                result = connector.fetch(step)
                rows = result.rows
                trace.native_query = result.native_query
                used = 1
            else:
                rows = []
                for dep in step.depends_on:
                    rows.extend(aliases.get(dep, []))
                rows = apply_in_memory(step, rows)
            aliases[step.produces] = rows
            trace.row_count = len(rows)
            trace.status = "done"
        except Exception as exc:
            trace.status = "failed"
            trace.error = str(exc)
            trace.elapsed_ms = (time.perf_counter() - started) * 1000
            self._emit("step_finished", trace.model_dump())
            raise
        trace.elapsed_ms = (time.perf_counter() - started) * 1000
        self._emit("step_finished", trace.model_dump())
        return trace, used

    def _execute_join(
        self, join: Join, aliases: dict[str, list[dict[str, Any]]], traces: list[StepTrace]
    ) -> None:
        trace = StepTrace(
            step_id=f"join:{join.produces}",
            op="join",
            store="engine",
            entity=f"{join.op}: {join.left} = {join.right}",
            status="running",
        )
        self._emit("step_started", trace.model_dump())
        started = time.perf_counter()
        left_alias, _ = _split(join.left)
        right_alias, _ = _split(join.right)
        merged = hash_join(
            aliases.get(left_alias, []),
            aliases.get(right_alias, []),
            join.left,
            join.right,
            join.resolved_type,
        )
        aliases[join.produces] = merged
        trace.row_count = len(merged)
        trace.elapsed_ms = (time.perf_counter() - started) * 1000
        trace.status = "done"
        trace.native_query = f"{join.op} on {join.left} = {join.right} ({join.resolved_type})"
        traces.append(trace)
        self._emit("step_finished", trace.model_dump())
