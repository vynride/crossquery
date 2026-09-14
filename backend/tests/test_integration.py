from __future__ import annotations

import pytest

from app.config import get_settings
from app.connectors.mongo import MongoConnector
from app.connectors.postgres import PostgresConnector
from app.models.plan import Predicate, Step, StepParams


@pytest.fixture
def pg() -> PostgresConnector:
    settings = get_settings()
    connector = PostgresConnector(
        "postgres:insurance",
        {
            "host": settings.src_pg_host,
            "port": settings.src_pg_port,
            "db": settings.src_pg_db,
            "user": settings.src_pg_user,
            "password": settings.src_pg_password,
        },
    )
    if not connector.test_connection():
        pytest.skip("PostgreSQL not available")
    return connector


@pytest.fixture
def mongo() -> MongoConnector:
    settings = get_settings()
    connector = MongoConnector(
        "mongo:insurance", {"uri": settings.src_mongo_uri, "db": settings.src_mongo_db}
    )
    if not connector.test_connection():
        pytest.skip("MongoDB not available")
    return connector


def test_postgres_introspects_insurance(pg: PostgresConnector):
    fragment = pg.introspect()
    names = {entity.name for entity in fragment.entities}
    assert {"claims", "policies", "policyholders", "payments"} <= names


def test_postgres_filters_claim(pg: PostgresConnector):
    step = Step(
        id="s1",
        store="postgres:insurance",
        entity="claims",
        op="filter",
        params=StepParams(where=[Predicate(column="claim_no", op="eq", value="CL-2024-00001")]),
        select=["claim_no", "policy_id"],
        produces="c",
    )
    result = pg.fetch(step)
    assert result.row_count == 1
    assert result.rows[0]["claim_no"] == "CL-2024-00001"


def test_mongo_introspects_insurance(mongo: MongoConnector):
    fragment = mongo.introspect()
    names = {entity.name for entity in fragment.entities}
    assert {"adjuster_notes", "correspondence"} <= names


def test_mongo_filters_notes(mongo: MongoConnector):
    step = Step(
        id="s1",
        store="mongo:insurance",
        entity="adjuster_notes",
        op="filter",
        params=StepParams(where=[Predicate(column="claim_no", op="eq", value="CL-2024-00001")]),
        select=["claim_no", "note"],
        produces="n",
    )
    result = mongo.fetch(step)
    assert result.row_count >= 1
    assert all(row["claim_no"] == "CL-2024-00001" for row in result.rows)
