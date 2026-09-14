from __future__ import annotations

import json
from typing import Any

from app.models.plan import Plan
from app.planner.llm import LLMClient, LLMNotConfigured

_MAX_SUMMARY_ROWS = 20


def _display_columns(rows: list[dict[str, Any]], plan: Plan) -> list[str]:
    if not rows:
        return []
    stripped: dict[str, list[str]] = {}
    for key in rows[0]:
        short = key.split(".", 1)[1] if "." in key else key
        stripped.setdefault(short, []).append(key)
    display: list[str] = []
    for keys in stripped.values():
        display.extend(keys if len(keys) > 1 else keys[:1])
    return display


def _alias_sources(plan: Plan) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for step in plan.steps:
        mapping[step.produces] = step.store
    return mapping


class Fusion:
    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm

    def build(
        self, plan: Plan, rows: list[dict[str, Any]], final_alias: str
    ) -> dict[str, Any]:
        sources = sorted({step.store for step in plan.steps})
        columns = _display_columns(rows, plan)
        summary = self._summary(plan, rows, sources)
        return {
            "question": plan.question,
            "intent": plan.intent,
            "summary": summary,
            "sources": sources,
            "final_alias": final_alias,
            "columns": columns,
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
