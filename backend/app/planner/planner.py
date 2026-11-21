from __future__ import annotations

from pydantic import ValidationError as SchemaValidationError

from app.models.catalog import CandidateLink, CatalogFragment
from app.models.plan import Plan
from app.planner.llm import LLMClient, LLMInvalidJSON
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
- `depends_on` lists `produces` aliases (the output names), NEVER step `id`s.
- For "how many" / "count" / "total" questions use an `aggregate` step with func `count`
  (column=null for count(*)) — never return the raw rows.
- Cross-store relationships are expressed as joins or lookups between the `produces` aliases of two steps.
- `left`/`right` of a join or lookup use the form "<alias>.<column>". Set `op` to `lookup` for
  lookup semantics (the same deterministic engine-side key matching).
- JOIN CHAINING: to combine more than two sources, chain joins. A later join MUST use the
  `produces` alias of an earlier join as one side. Every step's output must contribute to the
  final result; never leave a step disconnected from the join tree. The final answer is the one
  alias that no join consumes.
- Supported ops: scan, filter, project, sort, limit, aggregate, group_by.
- Predicate ops: eq, ne, gt, gte, lt, lte, in, contains, starts_with, is_null; nested `and`,
  `or`, and `not` use a `predicates` array.
- Aggregation funcs: count, sum, avg, min, max (set column=null for count(*)).
- Prefer pushing filters into base steps. Use a join when the question spans stores.
- fusion.summary controls whether a short narrative is written; keep it true unless the user asks
  for raw rows only.
- If media:library/assets is present, retrieve images, audio transcripts, video frames and
  documents using op="semantic_search" and params.semantic={"query":"...", "top_k":10,
  "modalities":[], "entity_type":"claim", "entity_id":"CL-2024-00001", "min_score":0.0}.
  entity_type/entity_id are optional exact metadata filters; set them when the question identifies
  a particular claim. Media rows expose claim_no for joining to structured claims. Keep asset_id,
  name, content_url and source in selected media columns. Join media to claims with claim_no.
  Use a left join when compiling a complete case file so claims without media remain visible.
  Do not request semantic_search from PostgreSQL or MongoDB. For media-only questions one
  semantic_search step is sufficient. Never claim the media search is exhaustive: it is top-k.

Example of chaining four sources (claims, policies, policyholders, notes) into one answer:

  "steps": [
    {"id":"s1","store":"...","entity":"claims","op":"scan","produces":"claims_rows", ...},
    {"id":"s2","store":"...","entity":"policies","op":"scan","produces":"policy_rows", ...},
    {"id":"s3","store":"...","entity":"policyholders","op":"scan","produces":"holder_rows", ...},
    {"id":"s4","store":"...","entity":"adjuster_notes","op":"scan","produces":"notes_rows", ...}
  ],
  "joins": [
    {"left":"claims_rows.policy_id","right":"policy_rows.policy_id","type":"inner","produces":"claim_policy"},
    {"left":"claim_policy.policyholder_id","right":"holder_rows.policyholder_id","type":"inner","produces":"claim_policy_holder"},
    {"left":"claim_policy_holder.claim_no","right":"notes_rows.claim_no","type":"left","produces":"case_file"}
  ]

Note how each later join references the previous join's `produces` alias, and every step feeds
the chain.

Example of counting with a threshold (HAVING), e.g. "policyholders with more than 4 claims".
Join first, aggregate the join output, then filter the aggregate's own output:

  "steps": [
    {"id":"s1","store":"postgres:...","entity":"claims","op":"scan","select":["policy_id"],"produces":"claims_rows"},
    {"id":"s2","store":"postgres:...","entity":"policies","op":"scan","select":["policy_id","policyholder_id"],"produces":"policy_rows"},
    {"id":"s3","store":"postgres:...","entity":"claims","op":"aggregate","depends_on":["claim_policy"],
     "params":{"group_by":["policyholder_id"],"aggregations":[{"func":"count","column":null,"alias":"claim_count"}]},
     "produces":"holder_counts"},
    {"id":"s4","store":"postgres:...","entity":"claims","op":"filter","depends_on":["holder_counts"],
     "params":{"where":[{"column":"claim_count","op":"gt","value":4}]},"produces":"result"}
  ],
  "joins": [
    {"left":"claims_rows.policy_id","right":"policy_rows.policy_id","type":"inner","produces":"claim_policy"}
  ]

Every `depends_on` value must be a `produces` alias that appears in this plan. Return only the JSON."""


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


def normalize_plan(plan: Plan) -> Plan:
    """Deterministic cleanup of common LLM slips.

    `depends_on` occasionally references a step `id` instead of its `produces`
    alias; the intent is unambiguous, so map it across.
    """
    id_to_alias = {step.id: step.produces for step in plan.steps}
    aliases = {step.produces for step in plan.steps} | {join.produces for join in plan.joins}
    for step in plan.steps:
        step.depends_on = [
            dep if dep in aliases else id_to_alias.get(dep, dep) for dep in step.depends_on
        ]
    return plan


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
            try:
                raw = self.llm.structured(SYSTEM_PROMPT, prompt, schema, name="plan_v1")
                plan = normalize_plan(Plan.model_validate(raw))
                plan.question = question
                self.validator.validate(plan)
                return plan, retries
            except (ValidationError, SchemaValidationError, LLMInvalidJSON) as exc:
                error = str(exc)
                retries = attempt + 1
        raise ValidationError(error or "Plan failed validation")
