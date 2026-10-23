"""Expose semantic retrieval as a read-only source in the existing plan/executor DAG."""

from typing import ClassVar

from app.connectors.base import BaseConnector, ConnectorError
from app.execution.operators import apply_project
from app.models.catalog import AttributeInfo, CatalogFragment, EntityInfo
from app.models.results import QueryResult
from app.multimodal.models import SearchRequest

FIELDS = {
    "asset_id": "text",
    "name": "text",
    "modality": "text",
    "entity_type": "text",
    "entity_id": "text",
    "claim_no": "text",
    "excerpt": "text",
    "content_url": "text",
    "score": "numeric",
    "start": "numeric",
    "end": "numeric",
    "page": "integer",
    "source": "text",
}


class MediaConnector(BaseConnector):
    kind = "media"
    capabilities_set: ClassVar[set[str]] = {"semantic_search"}

    def __init__(self, service):
        super().__init__("media:library")
        self.service = service

    def test_connection(self):
        self.service.repository.counts()
        return True

    def introspect(self):
        return CatalogFragment(
            store=self.name,
            kind=self.kind,
            entities=[
                EntityInfo(
                    name="assets",
                    kind="media",
                    row_estimate=sum(self.service.repository.counts(connected_only=True).values()),
                    attributes=[
                        AttributeInfo(
                            name=name,
                            data_type=kind,
                            is_key_candidate=name in ("claim_no", "entity_id", "asset_id"),
                        )
                        for name, kind in FIELDS.items()
                    ],
                )
            ],
        )

    def explain(self, step):
        return (
            f"semantic_search({step.params.semantic.model_dump() if step.params.semantic else {}})"
        )

    def fetch(self, step):
        if step.params.semantic is None:
            raise ConnectorError("semantic_search requires params.semantic")
        request = SearchRequest.model_validate(step.params.semantic.model_dump())
        request.connected_only = True
        response = self.service.search(request)
        rows = []
        for hit in response["hits"]:
            asset = hit["asset"]
            rows.append(
                {
                    "asset_id": asset["id"],
                    "name": asset["name"],
                    "modality": asset["modality"],
                    "entity_type": asset["entity_type"],
                    "entity_id": asset["entity_id"],
                    "claim_no": asset["entity_id"] if asset["entity_type"] == "claim" else None,
                    "excerpt": hit["excerpt"],
                    "content_url": asset["content_url"],
                    "score": hit["score"],
                    "start": hit["start"],
                    "end": hit["end"],
                    "page": hit["page"],
                    "source": asset["source"],
                }
            )
        rows = apply_project(rows, step.select)
        return QueryResult(
            columns=step.select or list(FIELDS),
            rows=rows,
            row_count=len(rows),
            native_query=self.explain(step),
            elapsed_ms=response["elapsed_ms"],
        )
