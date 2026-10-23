from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.connectors.registry import build_connector, load_connectors
from app.evaluation.harness import EvaluationHarness, load_suite
from app.models.catalog import DataSourceInfo
from app.models.plan import Plan

_QUERIES_PATH = Path(__file__).resolve().parents[3] / "dataset" / "generated" / "queries.json"

router = APIRouter()


class ConnectionIn(BaseModel):
    name: str
    kind: str
    config: dict[str, Any] = {}


class QueryIn(BaseModel):
    question: str


class ExplainIn(BaseModel):
    plan: dict[str, Any]


def _store(request: Request):
    return request.app.state.store


def _pipeline(request: Request):
    return request.app.state.pipeline


def _runs(request: Request):
    return request.app.state.run_manager


def _ds_info(ds) -> DataSourceInfo:
    return DataSourceInfo(
        id=ds.id, name=ds.name, kind=ds.kind, status=ds.status, config=ds.config_json or {}
    )


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/connections")
def list_connections(request: Request) -> list[DataSourceInfo]:
    return [_ds_info(ds) for ds in _store(request).list_datasources()]


@router.post("/connections")
def add_connection(request: Request, body: ConnectionIn) -> DataSourceInfo:
    store = _store(request)
    connector = build_connector(body.kind, body.name, body.config)
    ok = connector.test_connection()
    ds = store.upsert_datasource(
        body.name, body.kind, body.config, status="connected" if ok else "failed"
    )
    return _ds_info(ds)


@router.post("/connections/{ds_id}/test")
def test_connection(request: Request, ds_id: int) -> dict[str, Any]:
    store = _store(request)
    ds = store.get_datasource(ds_id)
    if not ds:
        raise HTTPException(status_code=404, detail="Connection not found")
    connector = build_connector(ds.kind, ds.name, ds.config_json or {})
    ok = connector.test_connection()
    store.upsert_datasource(
        ds.name, ds.kind, ds.config_json or {}, status="connected" if ok else "failed"
    )
    return {"ok": ok}


@router.delete("/connections/{ds_id}")
def delete_connection(request: Request, ds_id: int) -> dict[str, bool]:
    if not _store(request).delete_datasource(ds_id):
        raise HTTPException(status_code=404, detail="Connection not found")
    return {"deleted": True}


@router.get("/catalog")
def get_catalog(request: Request) -> dict[str, Any]:
    fragments, links = _store(request).get_catalog()
    return {
        "datasources": [_ds_info(ds).model_dump() for ds in _store(request).list_datasources()],
        "stores": [fragment.model_dump() for fragment in fragments],
        "links": [link.model_dump() for link in links],
    }


@router.post("/catalog/refresh")
def refresh_catalog_endpoint(request: Request) -> dict[str, int]:
    return _pipeline(request).refresh_catalog()


@router.post("/query")
def submit_query(request: Request, body: QueryIn) -> dict[str, str]:
    run_id = _runs(request).start(body.question)
    return {"run_id": run_id}


@router.get("/query/{run_id}")
def get_query(request: Request, run_id: str) -> dict[str, Any]:
    run = _runs(request).get(run_id)
    if run:
        return run.model_dump()
    persisted = _store(request).get_run(run_id)
    if persisted:
        return {
            "id": persisted.id,
            "question": persisted.question,
            "status": persisted.status,
            "plan": persisted.plan_json,
            "validation_error": None,
            "traces": persisted.traces_json or [],
            "result": persisted.result_json,
            "metrics": {
                "planning_ms": persisted.planning_ms,
                "execution_ms": persisted.execution_ms,
                "subquery_count": persisted.subquery_count,
                "total_rows": persisted.total_rows,
                "retries": persisted.retries,
                "valid": persisted.valid,
            },
            "error": persisted.error,
        }
    raise HTTPException(status_code=404, detail="Run not found")


@router.post("/plan/explain")
def explain_plan(request: Request, body: ExplainIn) -> dict[str, Any]:
    plan = Plan.model_validate(body.plan)
    connectors = load_connectors(_store(request))
    steps = []
    for step in plan.steps:
        if step.depends_on:
            native = f"-- engine-side transform over {', '.join(step.depends_on)}"
        else:
            connector = connectors.get(step.store)
            native = connector.explain(step) if connector else "-- store unavailable"
        steps.append(
            {"id": step.id, "produces": step.produces, "native_query": native}
        )
    joins = [
        {
            "id": f"join:{join.produces}",
            "produces": join.produces,
            "native_query": f"{join.op} {join.left} = {join.right} ({join.resolved_type})",
        }
        for join in plan.joins
    ]
    return {"steps": steps, "joins": joins}


@router.get("/query/{run_id}/stream")
async def stream_query(request: Request, run_id: str) -> StreamingResponse:
    runs = _runs(request)
    if runs.get(run_id) is None:
        raise HTTPException(status_code=404, detail="Run not found")

    async def event_stream():
        index = 0
        while True:
            if await request.is_disconnected():
                break
            events, finished = runs.events(run_id, index)
            for event in events:
                yield f"event: {event['event']}\ndata: {json.dumps(event['data'], default=str)}\n\n"
                index += 1
            if finished and not events:
                break
            await asyncio.sleep(0.1)

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@router.post("/evaluation/run")
def start_evaluation(request: Request) -> dict[str, Any]:
    app = request.app
    if getattr(app.state, "eval_running", False):
        return {"status": "running"}
    app.state.eval_running = True
    app.state.eval_report = None

    def worker() -> None:
        try:
            suite = load_suite(_QUERIES_PATH)
            app.state.eval_report = EvaluationHarness(app.state.pipeline).run(suite)
        finally:
            app.state.eval_running = False

    threading.Thread(target=worker, daemon=True).start()
    return {"status": "started"}


@router.get("/evaluation/summary")
def evaluation_summary(request: Request) -> dict[str, Any]:
    app = request.app
    return {
        "running": getattr(app.state, "eval_running", False),
        "report": getattr(app.state, "eval_report", None),
    }


@router.get("/evaluation/runs")
def evaluation_runs(request: Request) -> list[dict[str, Any]]:
    runs = _store(request).list_runs()
    return [
        {
            "id": run.id,
            "question": run.question,
            "status": run.status,
            "created_at": run.created_at.isoformat() if run.created_at else None,
            "planning_ms": run.planning_ms,
            "execution_ms": run.execution_ms,
            "subquery_count": run.subquery_count,
            "total_rows": run.total_rows,
        }
        for run in runs
    ]
