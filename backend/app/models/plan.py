"""plan.v1 — the intermediate representation the LLM emits.

The plan is a normalized relational-algebra operator tree, not native queries.
Connectors compile the operators they receive into native SQL / Mongo syntax.
"""

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.multimodal.models import SearchRequest

Operator = Literal[
    "scan",
    "filter",
    "project",
    "sort",
    "limit",
    "aggregate",
    "group_by",
    "semantic_search",
]

PredicateOp = Literal[
    "eq",
    "ne",
    "gt",
    "gte",
    "lt",
    "lte",
    "in",
    "contains",
    "starts_with",
    "is_null",
    "and",
    "or",
    "not",
]

AggFunc = Literal["count", "sum", "avg", "min", "max"]


class Predicate(BaseModel):
    column: str | None = None
    op: PredicateOp
    value: Any = None
    predicates: list["Predicate"] = Field(default_factory=list)


class SortKey(BaseModel):
    column: str
    direction: Literal["asc", "desc"] = "asc"


class Aggregation(BaseModel):
    func: AggFunc
    column: str | None = None
    alias: str


class StepParams(BaseModel):
    semantic: SearchRequest | None = None
    where: list[Predicate] = Field(default_factory=list)
    sort: list[SortKey] = Field(default_factory=list)
    limit: int | None = None
    group_by: list[str] = Field(default_factory=list)
    aggregations: list[Aggregation] = Field(default_factory=list)


class Step(BaseModel):
    id: str
    store: str
    entity: str
    op: Operator
    params: StepParams = Field(default_factory=StepParams)
    select: list[str] = Field(default_factory=list)
    depends_on: list[str] = Field(default_factory=list)
    produces: str


class Join(BaseModel):
    left: str
    right: str
    type: Literal["inner", "left"] | None = None
    op: Literal["join", "lookup"] = "join"
    produces: str

    @property
    def resolved_type(self) -> Literal["inner", "left"]:
        return self.type or ("left" if self.op == "lookup" else "inner")


class Fusion(BaseModel):
    format: Literal["report", "table"] = "report"
    order_by: str | None = None
    attribution: bool = True
    summary: bool = True


class Plan(BaseModel):
    version: Literal["1.0"] = "1.0"
    question: str
    intent: str
    steps: list[Step] = Field(default_factory=list)
    joins: list[Join] = Field(default_factory=list)
    fusion: Fusion = Field(default_factory=Fusion)


def split_ref(ref: str) -> tuple[str, str]:
    alias, _, column = ref.rpartition(".")
    return alias, column


def produced_aliases(plan: Plan) -> set[str]:
    return {step.produces for step in plan.steps} | {join.produces for join in plan.joins}


def final_alias(plan: Plan) -> str | None:
    """The alias that is produced but never consumed by a join — the result root."""
    if not plan.steps and not plan.joins:
        return None
    if not plan.joins:
        return plan.steps[-1].produces
    consumed: set[str] = set()
    for join in plan.joins:
        consumed.add(split_ref(join.left)[0])
        consumed.add(split_ref(join.right)[0])
    for step in plan.steps:
        consumed.update(step.depends_on)
    sinks = produced_aliases(plan) - consumed
    if len(sinks) == 1:
        return next(iter(sinks))
    if plan.joins:
        return plan.joins[-1].produces
    return plan.steps[-1].produces


def contributing_aliases(plan: Plan) -> set[str]:
    """Every alias that feeds the final result, following joins and step inputs."""
    root = final_alias(plan)
    if root is None:
        return set()
    joins = {join.produces: join for join in plan.joins}
    steps = {step.produces: step for step in plan.steps}
    seen: set[str] = set()
    stack = [root]
    while stack:
        alias = stack.pop()
        if alias in seen:
            continue
        seen.add(alias)
        if alias in joins:
            join = joins[alias]
            stack.append(split_ref(join.left)[0])
            stack.append(split_ref(join.right)[0])
        if alias in steps:
            stack.extend(steps[alias].depends_on)
    return seen
