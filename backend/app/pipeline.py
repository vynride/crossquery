from __future__ import annotations

import threading
import time
import uuid
from typing import Any

from app.catalog.introspect import refresh_catalog
from app.catalog.store import CatalogStore
from app.connectors.registry import load_connectors
from app.execution.executor import Executor
from app.execution.fusion import Fusion
from app.models.results import RunMetrics, RunRecord, StepTrace
from app.planner.llm import LLMClient
from app.planner.planner import Planner
from app.planner.validator import Validator


def _noop(event: str, payload: dict[str, Any]) -> None:
    return None


class Pipeline:
    """Ties catalog, planner, validator, executor and fusion together."""

    def __init__(self, store: CatalogStore, llm: LLMClient) -> None:
        self.store = store
        self.llm = llm

    def refresh_catalog(self) -> dict[str, int]:
        connectors = load_connectors(self.store)
        stores, links = refresh_catalog(self.store, list(connectors.values()))
        return {"stores": stores, "links": links}

    def answer(self, question: str, emit=_noop) -> RunRecord:
        run = RunRecord(id=uuid.uuid4().hex[:12], question=question)
        try:
            run.status = "planning"
            emit("status", {"status": "planning"})

            fragments, links = self.store.get_catalog()
            connectors = load_connectors(self.store)
            validator = Validator(fragments, connectors)
            planner = Planner(self.llm, validator)

            planning_started = time.perf_counter()
            plan, retries = planner.plan(question, fragments, links)
            run.metrics.planning_ms = (time.perf_counter() - planning_started) * 1000
            run.metrics.retries = retries
            run.plan = plan.model_dump()
            run.status = "validating"
            emit("plan_ready", {"plan": run.plan, "retries": retries})

            run.status = "executing"
            emit("status", {"status": "executing"})
            executor = Executor(connectors, on_event=emit)
            aliases, traces, metrics, final_alias = executor.execute(plan)
            run.traces = traces
            run.metrics.execution_ms = metrics.execution_ms
            run.metrics.subquery_count = metrics.subquery_count
            run.metrics.total_rows = metrics.total_rows
            run.metrics.valid = True

            fusion = Fusion(self.llm)
            run.result = fusion.build(plan, aliases.get(final_alias, []), final_alias)
            emit("done", {"result": run.result, "metrics": run.metrics.model_dump()})
            run.status = "done"
        except Exception as exc:  # noqa: BLE001
            run.error = str(exc)
            emit("error", {"error": run.error})
            run.status = "failed"
        return run

    def persist(self, run: RunRecord) -> None:
        self.store.save_run(
            run_id=run.id,
            question=run.question,
            status=run.status,
            plan=run.plan,
            error=run.error,
            planning_ms=run.metrics.planning_ms,
            execution_ms=run.metrics.execution_ms,
            subquery_count=run.metrics.subquery_count,
            total_rows=run.metrics.total_rows,
            result=run.result,
            traces=[trace.model_dump() for trace in run.traces],
            retries=run.metrics.retries,
            valid=run.metrics.valid,
        )


class RunManager:
    def __init__(self, pipeline: Pipeline) -> None:
        self.pipeline = pipeline
        self._runs: dict[str, RunRecord] = {}
        self._events: dict[str, list[dict[str, Any]]] = {}
        self._lock = threading.Lock()

    def start(self, question: str) -> str:
        run_id = uuid.uuid4().hex[:12]
        run = RunRecord(id=run_id, question=question, status="pending")
        with self._lock:
            self._runs[run_id] = run
            self._events[run_id] = []

        def emit(event: str, payload: dict[str, Any]) -> None:
            with self._lock:
                self._events[run_id].append({"event": event, "data": payload})

        def worker() -> None:
            result = self.pipeline.answer(question, emit=emit)
            run.status = result.status
            run.plan = result.plan
            run.traces = result.traces
            run.result = result.result
            run.metrics = result.metrics
            run.error = result.error
            self.pipeline.persist(run)

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        return run_id

    def get(self, run_id: str) -> RunRecord | None:
        return self._runs.get(run_id)

    def events(self, run_id: str, start: int = 0) -> tuple[list[dict[str, Any]], bool]:
        run = self._runs.get(run_id)
        if run is None:
            return [], True
        with self._lock:
            events = self._events.get(run_id, [])[start:]
        finished = run.status in ("done", "failed")
        return events, finished


__all__ = ["Pipeline", "RunManager", "RunMetrics", "StepTrace"]
