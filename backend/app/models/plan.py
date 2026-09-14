"""plan.v1 — the intermediate representation the LLM emits.

The plan is a normalized relational-algebra operator tree, not native queries.
Connectors compile the operators they receive into native SQL / Mongo syntax.
"""

from typing import Any, Literal

from pydantic import BaseModel, Field

Operator = Literal[
    "scan",
    "filter",
    "project",
    "sort",
    "limit",
    "aggregate",
    "group_by",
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
]

AggFunc = Literal["count", "sum", "avg", "min", "max"]


class Predicate(BaseModel):
    column: str
    op: PredicateOp
    value: Any = None


class SortKey(BaseModel):
    column: str
    direction: Literal["asc", "desc"] = "asc"


class Aggregation(BaseModel):
    func: AggFunc
    column: str | None = None
    alias: str


class StepParams(BaseModel):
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
    type: Literal["inner", "left"] = "inner"
    produces: str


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
