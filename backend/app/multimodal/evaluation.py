"""Retrieval quality measured against explicitly labeled asset identifiers."""

from statistics import fmean

from pydantic import Field

from app.multimodal.models import SearchRequest


class RetrievalCase(SearchRequest):
    relevant_asset_ids: list[str] = Field(min_length=1, max_length=200)


def evaluate(service, cases: list[RetrievalCase]) -> dict:
    results = []
    for case in cases:
        relevant = set(case.relevant_asset_ids)
        for asset_id in relevant:
            asset = service.repository.get(asset_id)
            if not asset or asset["status"] != "ready":
                raise ValueError(f"Expected asset {asset_id} is missing or not ready")
        response = service.search(
            SearchRequest.model_validate(case.model_dump(exclude={"relevant_asset_ids"}))
        )
        ids = [hit["asset"]["id"] for hit in response["hits"]]
        matches = len(set(ids) & relevant)
        reciprocal_rank = next(
            (1 / rank for rank, value in enumerate(ids, 1) if value in relevant), 0.0
        )
        results.append(
            {
                "query": case.query,
                "retrieved_asset_ids": ids,
                "precision_at_k": matches / case.top_k,
                "recall_at_k": matches / len(relevant),
                "reciprocal_rank": reciprocal_rank,
                "elapsed_ms": response["elapsed_ms"],
            }
        )
    return {
        "results": results,
        "summary": {
            metric: fmean(row[metric] for row in results)
            for metric in ("precision_at_k", "recall_at_k", "reciprocal_rank", "elapsed_ms")
        },
    }
