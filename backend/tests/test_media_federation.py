from io import BytesIO

import pytest
from test_core import RowConnector, fragment
from test_media_service import FakeInference
from test_media_sources import ExistingBucket, connection

from app.config import Settings
from app.execution.executor import Executor
from app.models.plan import Plan
from app.multimodal.connector import MediaConnector
from app.multimodal.service import MediaService
from app.planner.validator import ValidationError, Validator


def connected_asset(media, tmp_path):
    bucket = ExistingBucket(tmp_path / "bucket")
    bucket.seed("claims/statement.txt", b"collision evidence", {"x-amz-meta-claim-no": "CL-1"})
    media.sources.storage_factory = lambda source: bucket
    source = media.sources.connect(connection(), schedule=False)
    media.sources.sync(source["id"])
    asset = media.repository.list()[0]
    media.process(asset["id"])
    return asset


def test_semantic_search_joins_claim_records(tmp_path):
    media = MediaService(Settings(multimodal_data_dir=str(tmp_path)), inference=FakeInference())
    asset = connected_asset(media, tmp_path)
    connector = MediaConnector(media)
    pg = RowConnector("pg", {"claims": [{"claim_no": "CL-1", "amount": 100}]})
    plan = Plan.model_validate(
        {
            "question": "Claim with evidence",
            "intent": "Case file",
            "steps": [
                {
                    "id": "claim",
                    "store": "pg",
                    "entity": "claims",
                    "op": "scan",
                    "produces": "claims",
                },
                {
                    "id": "media",
                    "store": "media:library",
                    "entity": "assets",
                    "op": "semantic_search",
                    "params": {"semantic": {"query": "crash", "entity_id": "CL-1"}},
                    "produces": "media",
                },
            ],
            "joins": [
                {
                    "left": "claims.claim_no",
                    "right": "media.claim_no",
                    "type": "left",
                    "produces": "case_file",
                }
            ],
        }
    )
    connectors = {"pg": pg, connector.name: connector}
    validator = Validator(
        [
            fragment("pg", "claims", {"claim_no": "text", "amount": "numeric"}),
            connector.introspect(),
        ],
        connectors,
    )
    validator.validate(plan)
    aliases, traces, metrics, final = Executor(connectors).execute(plan)
    assert aliases[final][0]["media.asset_id"] == asset["id"]
    assert aliases[final][0]["claims.amount"] == 100
    assert metrics.subquery_count == 2
    assert traces[1].native_query.startswith("semantic_search")
    plan.steps[1].params.semantic = None
    with pytest.raises(ValidationError, match="params.semantic"):
        validator.validate(plan)
    media.close()


def test_media_query_pipeline_sse_and_persisted_report(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.routes import router
    from app.catalog.store import CatalogStore
    from app.pipeline import Pipeline, RunManager

    media = MediaService(
        Settings(multimodal_data_dir=str(tmp_path / "files")), inference=FakeInference()
    )
    asset = connected_asset(media, tmp_path)

    class LLM:
        configured = False

        def structured(self, *args, **kwargs):
            return {
                "question": "q",
                "intent": "Find media",
                "steps": [
                    {
                        "id": "media",
                        "store": "media:library",
                        "entity": "assets",
                        "op": "semantic_search",
                        "params": {"semantic": {"query": "crash"}},
                        "produces": "evidence",
                    }
                ],
            }

    store = CatalogStore(f"sqlite:///{tmp_path}/catalog.db")
    store.init_db()
    pipeline = Pipeline(store, LLM(), media)
    app = FastAPI()
    app.state.store, app.state.pipeline, app.state.run_manager = (
        store,
        pipeline,
        RunManager(pipeline),
    )
    app.include_router(router)
    with TestClient(app) as client:
        run_id = client.post("/query", json={"question": "Find accident evidence"}).json()["run_id"]
        events = client.get(f"/query/{run_id}/stream").text
        assert "event: plan_ready" in events and "event: done" in events
        record = client.get(f"/query/{run_id}").json()
        assert record["result"]["media"][0]["asset_id"] == asset["id"]
        assert "media:library" in [
            fragment["store"] for fragment in client.get("/catalog").json()["stores"]
        ]
        app.state.run_manager = RunManager(pipeline)
        saved = client.get(f"/query/{run_id}").json()
        assert saved["result"]["media"][0]["asset_id"] == asset["id"]
    media.close()


def test_federation_reads_only_connected_sources(tmp_path):
    from app.models.plan import Step

    media = MediaService(
        Settings(multimodal_data_dir=str(tmp_path / "index")), inference=FakeInference()
    )
    legacy = media.ingest("legacy.txt", BytesIO(b"collision evidence"))
    media.process(legacy["id"])
    connector = MediaConnector(media)
    step = Step(
        id="s",
        store=connector.name,
        entity="assets",
        op="semantic_search",
        produces="evidence",
        params={"semantic": {"query": "crash"}},
    )
    assert connector.fetch(step).rows == []
    asset = connected_asset(media, tmp_path)
    assert [row["asset_id"] for row in connector.fetch(step).rows] == [asset["id"]]
    media.sources.repository.disconnect(asset["source_id"])
    assert connector.fetch(step).rows == []
    assert media.repository.get(legacy["id"]) is not None
    media.close()
