from __future__ import annotations

from app.models.catalog import CandidateLink, CatalogFragment
from app.models.plan import Plan
from app.planner.llm import LLMClient
from app.planner.validator import ValidationError, Validator

MAX_CORRECTIONS = 2

SYSTEM_PROMPT = """You are the query planner for CrossQuery, a read-only cross-database engine.

You translate a natural-language question into a plan.v1 JSON document. You NEVER write SQL or
Mongo queries directly and you NEVER access the databases.

Rules:
- Use only entities and attributes listed in the catalog. Never invent names.
- A step with an empty depends_on reads its entity directly (a base step). The connector compiles
  its filters/selects/aggregations into native queries.
- A step with depends_on transforms the rows of an upstream step; its columns must exist upstream.
- Cross-store relationships are expressed as joins between the `produces` aliases of two steps.
- `left`/`right` of a join use the form "<alias>.<column>".
- Supported ops: scan, filter, project, sort, limit, aggregate, group_by.
- Predicate ops: eq, ne, gt, gte, lt, lte, in, contains, starts_with, is_null.
- Aggregation funcs: count, sum, avg, min, max (set column=null for count(*)).
- Prefer pushing filters into base steps. Use a join when the question spans stores.
- fusion.summary controls whether a short narrative is written; keep it true unless the user asks
  for raw rows only.

Return only the JSON object."""


def catalog_to_text(fragments: list[CatalogFragment], links: list[CandidateLink]) -> str:
    lines: list[str] = []
    for fragment in fragments:
        lines.append(f"STORE {fragment.store} ({fragment.kind})")
        for entity in fragment.entities:
            lines.append(f"  ENTITY {entity.name} ({entity.kind}, ~{entity.row_estimate} rows)")
            for attr in entity.attributes:
                key = " [key]" if attr.is_key_candidate else ""
                samples = (
                    f" e.g. {attr.sample_values[:3]}" if attr.sample_values else ""
                )
                lines.append(f"    - {attr.name}: {attr.data_type}{key}{samples}")
    if links:
        lines.append("CANDIDATE CROSS-STORE LINKS (name+type+value evidence):")
        for link in links:
            lines.append(
                f"  {link.left_entity}.{link.left_attribute} <-> "
                f"{link.right_entity}.{link.right_attribute} (score {link.score})"
            )
    return "\n".join(lines)


class Planner:
    def __init__(self, llm: LLMClient, validator: Validator) -> None:
        self.llm = llm
        self.validator = validator

    def plan(
        self,
        question: str,
        fragments: list[CatalogFragment],
        links: list[CandidateLink],
    ) -> tuple[Plan, int]:
        catalog = catalog_to_text(fragments, links)
        schema = Plan.model_json_schema()
        user = (
            f"CATALOG:\n{catalog}\n\n"
            f"QUESTION: {question}\n\n"
            "Produce the plan.v1 JSON."
        )
        retries = 0
        error: str | None = None
        for attempt in range(MAX_CORRECTIONS + 1):
            prompt = user
            if error:
                prompt += (
                    f"\n\nThe previous plan failed validation with this error:\n{error}\n"
                    "Fix the plan and return a corrected JSON object."
                )
            raw = self.llm.structured(SYSTEM_PROMPT, prompt, schema, name="plan_v1")
            plan = Plan.model_validate(raw)
            plan.question = question
            try:
                self.validator.validate(plan)
                return plan, retries
            except ValidationError as exc:
                error = str(exc)
                retries = attempt + 1
        raise ValidationError(error or "Plan failed validation")
