from typing import Any, Literal

from pydantic import BaseModel, Field


class QueryResult(BaseModel):
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    row_count: int = 0
    native_query: str = ""
    elapsed_ms: float = 0.0


class StepTrace(BaseModel):
    step_id: str
    op: str
    store: str
    entity: str
    status: Literal["pending", "running", "done", "failed"] = "pending"
    native_query: str = ""
    row_count: int = 0
    elapsed_ms: float = 0.0
    error: str | None = None


class RunMetrics(BaseModel):
    planning_ms: float = 0.0
    execution_ms: float = 0.0
    subquery_count: int = 0
    total_rows: int = 0
    retries: int = 0
    valid: bool = False


class RunRecord(BaseModel):
    id: str
    question: str
    status: Literal["pending", "planning", "validating", "executing", "done", "failed"] = (
        "pending"
    )
    plan: dict[str, Any] | None = None
    validation_error: str | None = None
    traces: list[StepTrace] = Field(default_factory=list)
    result: dict[str, Any] | None = None
    metrics: RunMetrics = Field(default_factory=RunMetrics)
    error: str | None = None
