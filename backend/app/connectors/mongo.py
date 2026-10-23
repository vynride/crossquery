from __future__ import annotations

import time
from datetime import date, datetime
from typing import Any, ClassVar

from pymongo import MongoClient

from app.connectors.base import BaseConnector, ConnectorError
from app.models.catalog import AttributeInfo, CatalogFragment, EntityInfo
from app.models.plan import Predicate, Step
from app.models.results import QueryResult

_KEY_HINTS = ("_id", "_no", "_key", "id", "code", "email")


def _py_type(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, (datetime, date)):
        return "datetime"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return "unknown"


def _json_safe(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, list):
        return [_json_safe(v) for v in value]
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if type(value).__name__ == "ObjectId":
        return str(value)
    return value


class MongoConnector(BaseConnector):
    kind = "mongo"
    capabilities_set: ClassVar[set[str]] = {
        "scan", "filter", "project", "sort", "limit", "aggregate", "group_by"
    }

    def __init__(self, name: str, config: dict[str, Any] | None = None) -> None:
        super().__init__(name, config)
        self._client: MongoClient | None = None

    @property
    def client(self) -> MongoClient:
        if self._client is None:
            self._client = MongoClient(self.config["uri"], serverSelectionTimeoutMS=3000)
        return self._client

    @property
    def db(self) -> Any:
        return self.client[self.config["db"]]

    def test_connection(self) -> bool:
        try:
            self.client.admin.command("ping")
            return True
        except Exception:  # noqa: BLE001
            return False

    def introspect(self) -> CatalogFragment:
        entities: list[EntityInfo] = []
        for name in self.db.list_collection_names():
            samples = list(self.db[name].find({}).limit(200))
            fields: dict[str, str] = {}
            values: dict[str, list[Any]] = {}
            for doc in samples:
                for key, value in doc.items():
                    if key == "_id":
                        continue
                    fields.setdefault(key, _py_type(value))
                    if value is not None and len(values.get(key, [])) < 100:
                        values.setdefault(key, []).append(_json_safe(value))
            attributes = [
                AttributeInfo(
                    name=key,
                    data_type=dtype,
                    nullable=True,
                    is_key_candidate=any(h in key.lower() for h in _KEY_HINTS),
                    sample_values=values.get(key, []),
                )
                for key, dtype in fields.items()
            ]
            entities.append(
                EntityInfo(
                    name=name,
                    kind="collection",
                    row_estimate=self.db[name].estimated_document_count(),
                    attributes=attributes,
                )
            )
        return CatalogFragment(store=self.name, kind=self.kind, entities=entities)

    def _predicate(self, pred: Predicate) -> dict[str, Any]:
        op = pred.op
        value = pred.value
        if op in ("and", "or"):
            key = "$and" if op == "and" else "$or"
            return {key: [self._predicate(child) for child in pred.predicates]}
        if op == "not":
            return {"$nor": [self._predicate(pred.predicates[0])]}
        if pred.column is None:
            raise ConnectorError(f"Predicate {op!r} requires a column")
        if op == "eq":
            return {pred.column: value}
        if op == "ne":
            return {pred.column: {"$ne": value}}
        if op == "gt":
            return {pred.column: {"$gt": value}}
        if op == "gte":
            return {pred.column: {"$gte": value}}
        if op == "lt":
            return {pred.column: {"$lt": value}}
        if op == "lte":
            return {pred.column: {"$lte": value}}
        if op == "in":
            values = value if isinstance(value, list) else [value]
            return {pred.column: {"$in": values}}
        if op == "contains":
            return {pred.column: {"$regex": str(value), "$options": "i"}}
        if op == "starts_with":
            return {pred.column: {"$regex": f"^{value}", "$options": "i"}}
        if op == "is_null":
            return {pred.column: None}
        raise ConnectorError(f"Unsupported predicate op: {op}")

    def _filter(self, step: Step) -> dict[str, Any]:
        if not step.params.where:
            return {}
        return {"$and": [self._predicate(p) for p in step.params.where]}

    def _projection(self, step: Step) -> dict[str, int] | None:
        if not step.select:
            return {"_id": 0}
        return {name: 1 for name in step.select} | {"_id": 0}

    def _pipeline(self, step: Step) -> list[dict[str, Any]]:
        params = step.params
        pipeline: list[dict[str, Any]] = []
        match = self._filter(step)
        if match:
            pipeline.append({"$match": match})
        if params.group_by or params.aggregations:
            group: dict[str, Any] = {"_id": {key: f"${key}" for key in params.group_by} or None}
            for agg in params.aggregations:
                if agg.func == "count" and not agg.column:
                    group[agg.alias] = {"$sum": 1}
                else:
                    group[agg.alias] = {f"${agg.func}": f"${agg.column}"}
            project: dict[str, Any] = {"_id": 0}
            for key in params.group_by:
                project[key] = f"$_id.{key}"
            for agg in params.aggregations:
                project[agg.alias] = 1
            pipeline.append({"$group": group})
            pipeline.append({"$project": project})
        elif step.select:
            pipeline.append({"$project": self._projection(step)})
        if params.sort:
            pipeline.append(
                {"$sort": {key.column: -1 if key.direction == "desc" else 1 for key in params.sort}}
            )
        if params.limit is not None:
            pipeline.append({"$limit": params.limit})
        return pipeline

    def explain(self, step: Step) -> str:
        if step.op in ("aggregate", "group_by"):
            return f"db.{step.entity}.aggregate({self._pipeline(step)})"
        query = f"db.{step.entity}.find({self._filter(step) or '{}'}, {self._projection(step)})"
        if step.params.sort:
            sort = ", ".join(f'"{k.column}": {1 if k.direction == "asc" else -1}' for k in step.params.sort)
            query += f".sort({{{sort}}})"
        if step.params.limit is not None:
            query += f".limit({step.params.limit})"
        return query

    def fetch(self, step: Step) -> QueryResult:
        started = time.perf_counter()
        if step.op in ("aggregate", "group_by"):
            native = f"db.{step.entity}.aggregate({self._pipeline(step)})"
            rows = [_json_safe(doc) for doc in self.db[step.entity].aggregate(self._pipeline(step))]
        else:
            cursor = self.db[step.entity].find(
                self._filter(step), self._projection(step)
            )
            if step.params.sort:
                cursor = cursor.sort(
                    [(key.column, -1 if key.direction == "desc" else 1) for key in step.params.sort]
                )
            if step.params.limit is not None:
                cursor = cursor.limit(step.params.limit)
            native = self.explain(step)
            rows = [_json_safe(doc) for doc in cursor]
        elapsed = (time.perf_counter() - started) * 1000
        columns = list(rows[0].keys()) if rows else list(step.select)
        return QueryResult(
            columns=columns,
            rows=rows,
            row_count=len(rows),
            native_query=native,
            elapsed_ms=elapsed,
        )
