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
from app.models.plan import Join, Plan, Step
from app.models.results import RunMetrics, StepTrace

EventFn = Callable[[str, dict[str, Any]], None]


class ExecutionError(RuntimeError):
    pass


def _norm(value: Any) -> str:
    return "" if value is None else str(value).strip().lower()


def _split(ref: str) -> tuple[str, str]:
    alias, _, column = ref.rpartition(".")
    if not alias or not column:
        raise ExecutionError(f"Invalid column reference: {ref!r}")
    return alias, column


def _qualify(row: dict[str, Any], alias: str) -> dict[str, Any]:
    return {key if "." in key else f"{alias}.{key}": value for key, value in row.items()}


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
                out.append({**_qualify(left_row, left_alias), **_qualify(match, right_alias)})
        elif join_type == "left":
            nulls = {f"{right_alias}.{key}": None for key in right_keys}
            out.append({**_qualify(left_row, left_alias), **nulls})
    return out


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

        for step in self._topological(plan):
            trace = StepTrace(
                step_id=step.id,
                op=step.op,
                store=step.store,
                entity=step.entity,
                status="running",
            )
            self._emit("step_started", trace.model_dump())
            step_started = time.perf_counter()
            try:
                if not step.depends_on:
                    connector = self.connectors.get(step.store)
                    if connector is None:
                        raise ExecutionError(f"No connector for store {step.store!r}")
                    result = connector.fetch(step)
                    rows = result.rows
                    trace.native_query = result.native_query
                    subquery_count += 1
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
                trace.elapsed_ms = (time.perf_counter() - step_started) * 1000
                traces.append(trace)
                self._emit("step_finished", trace.model_dump())
                raise
            trace.elapsed_ms = (time.perf_counter() - step_started) * 1000
            traces.append(trace)
            self._emit("step_finished", trace.model_dump())

        for join in plan.joins:
            self._execute_join(join, aliases, traces)

        final_alias = plan.joins[-1].produces if plan.joins else (plan.steps[-1].produces if plan.steps else "")
        final_rows = aliases.get(final_alias, [])
        metrics = RunMetrics(
            execution_ms=(time.perf_counter() - started) * 1000,
            subquery_count=subquery_count,
            total_rows=len(final_rows),
            valid=True,
        )
        return aliases, traces, metrics, final_alias

    def _execute_join(
        self, join: Join, aliases: dict[str, list[dict[str, Any]]], traces: list[StepTrace]
    ) -> None:
        trace = StepTrace(
            step_id=f"join:{join.produces}",
            op="join",
            store="engine",
            entity=f"{join.left} = {join.right}",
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
            join.type,
        )
        aliases[join.produces] = merged
        trace.row_count = len(merged)
        trace.elapsed_ms = (time.perf_counter() - started) * 1000
        trace.status = "done"
        trace.native_query = f"hash join on {join.left} = {join.right} ({join.type})"
        traces.append(trace)
        self._emit("step_finished", trace.model_dump())

    def _topological(self, plan: Plan) -> list[Step]:
        pending = {step.id: step for step in plan.steps}
        done: set[str] = set()
        ordered: list[Step] = []
        while pending:
            progressed = False
            for step_id, step in list(pending.items()):
                if all(dep in done or dep not in pending for dep in step.depends_on):
                    ordered.append(step)
                    done.add(step_id)
                    del pending[step_id]
                    progressed = True
            if not progressed:
                raise ExecutionError("Cyclic or dangling dependency in plan steps")
        return ordered
