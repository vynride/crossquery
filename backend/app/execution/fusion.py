from __future__ import annotations

import json
from typing import Any

from app.execution.operators import apply_sort
from app.models.plan import Plan, SortKey, contributing_aliases, split_ref
from app.planner.llm import LLMClient, LLMNotConfigured

_MAX_SUMMARY_ROWS = 20


def _display_columns(rows: list[dict[str, Any]], plan: Plan) -> list[str]:
    if not rows:
        return []
    return list(rows[0].keys())


class Fusion:
    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm

    def build(
        self, plan: Plan, rows: list[dict[str, Any]], final_alias: str
    ) -> dict[str, Any]:
        if plan.fusion.order_by:
            rows = apply_sort(rows, [SortKey(column=plan.fusion.order_by)])
        contributing = contributing_aliases(plan)
        sources = sorted({step.store for step in plan.steps if step.produces in contributing})
        columns = _display_columns(rows, plan)
        summary = self._summary(plan, rows, sources) if plan.fusion.format == "report" else ""
        steps = {step.produces: step for step in plan.steps}
        joins = {join.produces: join for join in plan.joins}
        alias_sources: dict[str, set[str]] = {}

        def sources_for(alias: str) -> set[str]:
            if alias in alias_sources:
                return alias_sources[alias]
            if alias in steps:
                step = steps[alias]
                values = {step.store} if not step.depends_on else set().union(
                    *(sources_for(dep) for dep in step.depends_on)
                )
            elif alias in joins:
                join = joins[alias]
                values = set().union(
                    sources_for(split_ref(join.left)[0]),
                    sources_for(split_ref(join.right)[0]),
                )
            else:
                values = set()
            alias_sources[alias] = values
            return values

        for alias in contributing:
            sources_for(alias)
        column_sources: dict[str, list[str]] = {}
        for column in columns:
            alias = column.partition(".")[0] if "." in column else None
            source = alias_sources.get(alias, set()) if alias else set()
            if source:
                column_sources[column] = sorted(source)
            else:
                matching = {src for join in plan.joins for ref in (join.left, join.right)
                            if split_ref(ref)[1] == column
                            for src in alias_sources.get(split_ref(ref)[0], set())}
                column_sources[column] = sorted(matching or set(sources))
        return {
            "question": plan.question,
            "intent": plan.intent,
            "summary": summary,
            "sources": sources,
            "final_alias": final_alias,
            "columns": columns,
            "column_sources": column_sources if plan.fusion.attribution else {},
            "rows": rows,
            "row_count": len(rows),
            "attribution": plan.fusion.attribution,
        }

    def _summary(
        self, plan: Plan, rows: list[dict[str, Any]], sources: list[str]
    ) -> str:
        if not plan.fusion.summary:
            return ""
        if self.llm.configured:
            try:
                sample = rows[:_MAX_SUMMARY_ROWS]
                user = (
                    f"Question: {plan.question}\n"
                    f"Rows returned: {len(rows)}\n"
                    f"Data: {json.dumps(sample, default=str)[:4000]}\n\n"
                    "Write 2-3 sentences summarising what was found. "
                    "Use only the data above; do not invent values."
                )
                return self.llm.text(
                    "You summarise database query results factually and concisely.",
                    user,
                ).strip()
            except (LLMNotConfigured, Exception):  # noqa: BLE001, S110
                pass
        stores = ", ".join(sources) if sources else "the connected stores"
        return (
            f"Retrieved {len(rows)} row(s) from {stores} for this request."
        )
