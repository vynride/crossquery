from __future__ import annotations

from typing import Any, ClassVar

import pytest

from app.connectors.base import BaseConnector
from app.execution.executor import Executor, hash_join
from app.execution.operators import apply_aggregate, apply_filter, apply_project
from app.models.catalog import AttributeInfo, CatalogFragment, EntityInfo
from app.models.plan import Aggregation, Plan, Predicate, Step
from app.models.results import QueryResult
from app.planner.planner import Planner, normalize_plan
from app.planner.validator import ValidationError, Validator


class FakeConnector(BaseConnector):
    kind = "fake"
    capabilities_set: ClassVar[set[str]] = {
        "scan", "filter", "project", "sort", "limit", "aggregate", "group_by"
    }

    def __init__(self, name: str, rows: list[dict[str, Any]] | None = None) -> None:
        super().__init__(name, {})
        self.rows = rows or []

    def test_connection(self) -> bool:
        return True

    def introspect(self) -> CatalogFragment:
        return CatalogFragment(store=self.name, kind=self.kind)

    def fetch(self, step: Step) -> QueryResult:
        return QueryResult(
            columns=list(self.rows[0].keys()) if self.rows else [],
            rows=self.rows,
            row_count=len(self.rows),
            native_query=f"select * from {step.entity}",
        )

    def explain(self, step: Step) -> str:
        return f"select * from {step.entity}"


def fragment(store: str, entity: str, attrs: dict[str, str]) -> CatalogFragment:
    return CatalogFragment(
        store=store,
        kind="postgres" if store.startswith("pg") else "mongo",
        entities=[
            EntityInfo(
                name=entity,
                attributes=[AttributeInfo(name=n, data_type=t) for n, t in attrs.items()],
            )
        ],
    )


@pytest.fixture
def catalog() -> list[CatalogFragment]:
    return [
        fragment("pg", "claims", {"claim_no": "text", "policy_id": "text", "amount": "numeric"}),
        fragment("mongo", "notes", {"claim_no": "string", "note": "string"}),
    ]


@pytest.fixture
def connectors() -> dict[str, FakeConnector]:
    return {"pg": FakeConnector("pg"), "mongo": FakeConnector("mongo")}


# ---- operators ----

def test_apply_filter():
    rows = [{"a": 1}, {"a": 5}, {"a": 10}]
    out = apply_filter(rows, [Predicate(column="a", op="gt", value=4)])
    assert [r["a"] for r in out] == [5, 10]


def test_apply_project():
    rows = [{"a": 1, "b": 2}]
    assert apply_project(rows, ["b"]) == [{"b": 2}]


def test_apply_aggregate():
    rows = [{"g": "x", "v": 10}, {"g": "x", "v": 20}, {"g": "y", "v": 5}]
    out = apply_aggregate(rows, ["g"], [Aggregation(func="sum", column="v", alias="total")])
    by_group = {r["g"]: r["total"] for r in out}
    assert by_group == {"x": 30, "y": 5}


# ---- validator ----

def _plan(**kwargs) -> Plan:
    base = {
        "question": "q",
        "intent": "i",
        "steps": [
            Step(id="s1", store="pg", entity="claims", op="filter", produces="c"),
            Step(id="s2", store="mongo", entity="notes", op="scan", produces="n"),
        ],
        "joins": [],
    }
    base.update(kwargs)
    return Plan.model_validate(base)


def test_validator_accepts_valid_plan(catalog, connectors):
    plan = _plan(
        joins=[{"left": "c.claim_no", "right": "n.claim_no", "type": "inner", "produces": "j"}]
    )
    Validator(catalog, connectors).validate(plan)


def test_validator_rejects_unknown_entity(catalog, connectors):
    plan = _plan(
        steps=[Step(id="s1", store="pg", entity="ghosts", op="scan", produces="c")],
        joins=[],
    )
    with pytest.raises(ValidationError):
        Validator(catalog, connectors).validate(plan)


def test_validator_rejects_unknown_column(catalog, connectors):
    plan = _plan(
        steps=[
            Step(
                id="s1",
                store="pg",
                entity="claims",
                op="filter",
                params={"where": [Predicate(column="nope", op="eq", value=1)]},
                produces="c",
            )
        ],
        joins=[],
    )
    with pytest.raises(ValidationError):
        Validator(catalog, connectors).validate(plan)


def test_validator_rejects_disconnected_step(catalog, connectors):
    plan = _plan(
        steps=[
            Step(id="s1", store="pg", entity="claims", op="scan", produces="c"),
            Step(id="s2", store="mongo", entity="notes", op="scan", produces="n"),
            Step(id="s3", store="pg", entity="claims", op="scan", produces="orphan"),
        ],
        joins=[{"left": "c.claim_no", "right": "n.claim_no", "type": "inner", "produces": "j"}],
    )
    with pytest.raises(ValidationError):
        Validator(catalog, connectors).validate(plan)


def test_validator_rejects_unknown_store(catalog, connectors):
    plan = _plan(
        steps=[Step(id="s1", store="oracle", entity="claims", op="scan", produces="c")],
        joins=[],
    )
    with pytest.raises(ValidationError):
        Validator(catalog, connectors).validate(plan)


# ---- executor / join ----

def test_hash_join_inner_and_left():
    left = [{"claim_no": "A", "policy_id": "P1"}, {"claim_no": "B", "policy_id": "P2"}]
    right = [{"claim_no": "A", "note": "hi"}]
    inner = hash_join(left, right, "l.claim_no", "r.claim_no", "inner")
    assert len(inner) == 1
    assert inner[0]["r.note"] == "hi"
    left_join = hash_join(left, right, "l.claim_no", "r.claim_no", "left")
    assert len(left_join) == 2
    assert left_join[1]["r.note"] is None


class RowConnector(FakeConnector):
    def __init__(self, name: str, by_entity: dict[str, list[dict[str, Any]]]) -> None:
        super().__init__(name)
        self.by_entity = by_entity

    def fetch(self, step: Step) -> QueryResult:
        rows = self.by_entity.get(step.entity, [])
        return QueryResult(
            columns=list(rows[0].keys()) if rows else [],
            rows=rows,
            row_count=len(rows),
            native_query=f"scan {step.entity}",
        )


def test_step_can_depend_on_a_join_output():
    claims = [{"claim_id": f"c{i}", "policy_id": "P1"} for i in range(5)]
    claims.append({"claim_id": "c9", "policy_id": "P2"})
    policies = [
        {"policy_id": "P1", "policyholder_id": "H1"},
        {"policy_id": "P2", "policyholder_id": "H2"},
    ]
    row_connector = RowConnector("pg", {"claims": claims, "policies": policies})
    cat = [
        CatalogFragment(
            store="pg",
            kind="postgres",
            entities=[
                EntityInfo(
                    name="claims",
                    attributes=[
                        AttributeInfo(name="claim_id", data_type="text"),
                        AttributeInfo(name="policy_id", data_type="text"),
                    ],
                ),
                EntityInfo(
                    name="policies",
                    attributes=[
                        AttributeInfo(name="policy_id", data_type="text"),
                        AttributeInfo(name="policyholder_id", data_type="text"),
                    ],
                ),
            ],
        )
    ]
    plan = Plan.model_validate(
        {
            "question": "q",
            "intent": "i",
            "steps": [
                {"id": "s1", "store": "pg", "entity": "claims", "op": "scan",
                 "select": ["policy_id"], "produces": "claims_rows"},
                {"id": "s2", "store": "pg", "entity": "policies", "op": "scan",
                 "select": ["policy_id", "policyholder_id"], "produces": "policy_rows"},
                {"id": "s3", "store": "pg", "entity": "claims", "op": "aggregate",
                 "depends_on": ["claim_policy"],
                 "params": {"group_by": ["policyholder_id"],
                            "aggregations": [{"func": "count", "column": None, "alias": "claim_count"}]},
                 "produces": "holder_counts"},
                {"id": "s4", "store": "pg", "entity": "claims", "op": "filter",
                 "depends_on": ["holder_counts"],
                 "params": {"where": [{"column": "claim_count", "op": "gt", "value": 4}]},
                 "produces": "result"},
            ],
            "joins": [
                {"left": "claims_rows.policy_id", "right": "policy_rows.policy_id",
                 "type": "inner", "produces": "claim_policy"}
            ],
        }
    )
    Validator(cat, {"pg": row_connector}).validate(plan)
    aliases, _traces, _metrics, final = Executor({"pg": row_connector}).execute(plan)
    assert final == "result"
    assert len(aliases["result"]) == 1
    assert aliases["result"][0]["policyholder_id"] == "H1"
    assert aliases["result"][0]["claim_count"] == 5


def test_executor_runs_steps_and_join():
    connectors = {
        "pg": FakeConnector("pg", [{"claim_no": "A", "amount": 10}]),
        "mongo": FakeConnector("mongo", [{"claim_no": "A", "note": "x"}]),
    }
    plan = _plan(
        joins=[{"left": "c.claim_no", "right": "n.claim_no", "type": "inner", "produces": "j"}]
    )
    aliases, traces, metrics, final = Executor(connectors).execute(plan)
    assert final == "j"
    assert len(aliases["j"]) == 1
    assert metrics.subquery_count == 2
    assert metrics.valid is True
    assert all(t.status == "done" for t in traces)


# ---- planner self-correction ----

class FakeLLM:
    configured = True

    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self.responses = list(responses)
        self.calls = 0

    def structured(self, system, user, schema, name="plan", temperature=None):
        self.calls += 1
        return self.responses.pop(0)

    def text(self, system, user, temperature=None):
        return "summary"


def _simple_plan() -> Plan:
    return Plan.model_validate(
        {
            "question": "q",
            "intent": "i",
            "steps": [Step(id="s1", store="pg", entity="claims", op="scan", produces="c")],
            "joins": [],
        }
    )


def test_normalize_plan_maps_step_ids_to_aliases():
    plan = Plan.model_validate(
        {
            "question": "q",
            "intent": "i",
            "steps": [
                Step(id="s1", store="pg", entity="claims", op="scan", produces="c"),
                Step(
                    id="s2",
                    store="pg",
                    entity="claims",
                    op="aggregate",
                    depends_on=["s1"],
                    produces="agg",
                ),
            ],
            "joins": [],
        }
    )
    assert normalize_plan(plan).steps[1].depends_on == ["c"]


def test_planner_returns_valid_plan(catalog, connectors):
    llm = FakeLLM([_simple_plan().model_dump()])
    plan, retries = Planner(llm, Validator(catalog, connectors)).plan("q", catalog, [])
    assert retries == 0
    assert plan.steps


def test_planner_self_corrects(catalog, connectors):
    bad = _plan(
        steps=[Step(id="s1", store="pg", entity="ghosts", op="scan", produces="c")], joins=[]
    ).model_dump()
    good = _simple_plan().model_dump()
    llm = FakeLLM([bad, good])
    _plan_out, retries = Planner(llm, Validator(catalog, connectors)).plan("q", catalog, [])
    assert retries == 1
    assert llm.calls == 2
