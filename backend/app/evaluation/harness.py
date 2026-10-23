"""Evaluation harness: run the ground-truth query suite through the pipeline
and score plan validity, result correctness, and latency."""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path
from typing import Any

from app.pipeline import Pipeline


def _row_value(row: dict[str, Any], column: str) -> Any:
    if column in row:
        return row[column]
    matches = [key for key in row if key.endswith("." + column)]
    if matches:
        return row[matches[0]]
    return None


def extract_values(rows: list[dict[str, Any]], columns: list[str]) -> set[str]:
    values: set[str] = set()
    for row in rows:
        for column in columns:
            value = _row_value(row, column)
            if value is None:
                continue
            if isinstance(value, list):
                values.update(str(item) for item in value)
            else:
                values.add(str(value))
            break
    return values


def all_scalars(rows: list[dict[str, Any]]) -> set[str]:
    values: set[str] = set()
    for row in rows:
        for value in row.values():
            if isinstance(value, list):
                values.update(str(item) for item in value)
            elif value is not None:
                values.add(str(value))
    return values


def score_entry(entry: dict[str, Any], rows: list[dict[str, Any]]) -> float:
    expected = [str(v) for v in entry["expected"]]
    if entry["mode"] == "set":
        expected_set = set(expected)
        got = extract_values(rows, entry["columns"])
        if not expected_set:
            return 1.0 if not got else 0.0
        true_positive = len(expected_set & got)
        precision = true_positive / len(got) if got else 0.0
        recall = true_positive / len(expected_set)
        if precision + recall == 0:
            return 0.0
        return 2 * precision * recall / (precision + recall)

    scalars = extract_values(rows, entry["columns"]) | all_scalars(rows)
    found = sum(1 for value in expected if value in scalars)
    return found / len(expected) if expected else 1.0


class EvaluationHarness:
    def __init__(self, pipeline: Pipeline) -> None:
        self.pipeline = pipeline

    def run(self, suite: list[dict[str, Any]]) -> dict[str, Any]:
        results: list[dict[str, Any]] = []
        for entry in suite:
            run = self.pipeline.answer(entry["question"])
            self.pipeline.persist(run)
            rows = (run.result or {}).get("rows", []) if run.status == "done" else []
            score = score_entry(entry, rows) if run.status == "done" else 0.0
            results.append(
                {
                    "id": entry["id"],
                    "question": entry["question"],
                    "category": entry["category"],
                    "status": run.status,
                    "score": round(score, 4),
                    "row_count": len(rows),
                    "planning_ms": round(run.metrics.planning_ms, 1),
                    "execution_ms": round(run.metrics.execution_ms, 1),
                    "subquery_count": run.metrics.subquery_count,
                    "retries": run.metrics.retries,
                    "error": run.error,
                }
            )
        return {"results": results, "summary": self._summary(results)}

    @staticmethod
    def _summary(results: list[dict[str, Any]]) -> dict[str, Any]:
        if not results:
            return {}
        scores = [r["score"] for r in results]
        valid = [r for r in results if r["status"] == "done"]
        planning = [r["planning_ms"] for r in valid]
        execution = [r["execution_ms"] for r in valid]
        return {
            "queries": len(results),
            "plan_validity": round(len(valid) / len(results), 4),
            "mean_score": round(statistics.fmean(scores), 4),
            "perfect": sum(1 for s in scores if s >= 0.999),
            "mean_planning_ms": round(statistics.fmean(planning), 1) if planning else 0.0,
            "mean_execution_ms": round(statistics.fmean(execution), 1) if execution else 0.0,
        }


def load_suite(path: str | Path) -> list[dict[str, Any]]:
    return json.loads(Path(path).read_text())


def main() -> None:
    from app.catalog.store import CatalogStore
    from app.config import get_settings
    from app.planner.llm import LLMClient

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--queries",
        default=str(Path(__file__).resolve().parents[3] / "dataset" / "generated" / "queries.json"),
    )
    args = parser.parse_args()

    settings = get_settings()
    store = CatalogStore(settings.catalog_database_url)
    pipeline = Pipeline(store, LLMClient(settings))
    suite = load_suite(args.queries)
    report = EvaluationHarness(pipeline).run(suite)
    print(json.dumps(report["summary"], indent=2))
    for result in report["results"]:
        flag = "OK " if result["score"] >= 0.999 else "!! "
        print(f"{flag}{result['id']} score={result['score']} rows={result['row_count']}")


if __name__ == "__main__":
    main()
