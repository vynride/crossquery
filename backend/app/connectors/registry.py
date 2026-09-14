from __future__ import annotations

from typing import Any

from app.catalog.store import CatalogStore
from app.config import get_settings
from app.connectors.base import BaseConnector
from app.connectors.mongo import MongoConnector
from app.connectors.postgres import PostgresConnector

_KINDS = {"postgres": PostgresConnector, "mongo": MongoConnector}


def default_connections() -> list[tuple[str, str, dict[str, Any]]]:
    settings = get_settings()
    return [
        (
            "postgres:insurance",
            "postgres",
            {
                "host": settings.src_pg_host,
                "port": settings.src_pg_port,
                "db": settings.src_pg_db,
                "user": settings.src_pg_user,
                "password": settings.src_pg_password,
            },
        ),
        (
            "mongo:insurance",
            "mongo",
            {"uri": settings.src_mongo_uri, "db": settings.src_mongo_db},
        ),
    ]


def build_connector(kind: str, name: str, config: dict[str, Any]) -> BaseConnector:
    cls = _KINDS.get(kind)
    if cls is None:
        raise ValueError(f"Unknown connector kind: {kind}")
    return cls(name, config)


def ensure_defaults(store: CatalogStore) -> None:
    for name, kind, config in default_connections():
        store.upsert_datasource(name, kind, config)


def load_connectors(store: CatalogStore) -> dict[str, BaseConnector]:
    connectors: dict[str, BaseConnector] = {}
    for ds in store.list_datasources():
        if ds.kind in _KINDS:
            connectors[ds.name] = build_connector(ds.kind, ds.name, ds.config_json or {})
    return connectors
