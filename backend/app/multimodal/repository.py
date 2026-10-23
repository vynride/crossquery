"""Durable asset/job state and vectors; PostgreSQL uses pgvector, SQLite exact cosine."""

from __future__ import annotations

from datetime import UTC, datetime
from math import isfinite, sqrt
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import JSON, ForeignKey, String, create_engine, delete, func, inspect, select, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from app.multimodal.models import IndexedPart, SearchRequest


def now() -> str:
    return datetime.now(UTC).isoformat()


class Base(DeclarativeBase):
    pass


class Asset(Base):
    __tablename__ = "media_assets"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str]
    modality: Mapped[str] = mapped_column(index=True)
    mime_type: Mapped[str]
    object_key: Mapped[str]
    source: Mapped[str]
    size: Mapped[int]
    sha256: Mapped[str]
    managed: Mapped[bool] = mapped_column(default=True)
    source_id: Mapped[str | None] = mapped_column(String(32), index=True)
    source_etag: Mapped[str | None]
    source_revision: Mapped[int] = mapped_column(default=0)
    entity_type: Mapped[str | None] = mapped_column(index=True)
    entity_id: Mapped[str | None] = mapped_column(index=True)
    status: Mapped[str] = mapped_column(default="queued", index=True)
    error: Mapped[str | None]
    part_count: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[str] = mapped_column(default=now)
    updated_at: Mapped[str] = mapped_column(default=now)


class Segment(Base):
    __tablename__ = "media_segments"
    id: Mapped[int] = mapped_column(primary_key=True)
    asset_id: Mapped[str] = mapped_column(ForeignKey("media_assets.id"), index=True)
    space: Mapped[str] = mapped_column(index=True)
    model: Mapped[str] = mapped_column(index=True)
    embedding: Mapped[Any] = mapped_column(Vector().with_variant(JSON(), "sqlite"))
    text: Mapped[str]
    start: Mapped[float | None]
    end: Mapped[float | None]
    page: Mapped[int | None]


def asset_dict(asset: Asset) -> dict[str, Any]:
    return {column.name: getattr(asset, column.name) for column in Asset.__table__.columns}


class MediaRepository:
    def __init__(self, url: str):
        options = {"check_same_thread": False, "timeout": 30} if url.startswith("sqlite") else {}
        self.engine = create_engine(url, connect_args=options, pool_pre_ping=True)
        self.sessions = sessionmaker(self.engine, expire_on_commit=False)

    def init(self):
        from app.multimodal.source_repository import Source  # noqa: F401 -- register shared tables

        if self.engine.dialect.name == "postgresql":
            with self.engine.begin() as connection:
                connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        Base.metadata.create_all(self.engine)
        columns = {column["name"] for column in inspect(self.engine).get_columns("media_assets")}
        with self.engine.begin() as connection:
            for name, sql_type in {
                "source_id": "VARCHAR(32)",
                "source_etag": "TEXT",
                "source_revision": "INTEGER NOT NULL DEFAULT 0",
            }.items():
                if name not in columns:
                    connection.execute(
                        text(f"ALTER TABLE media_assets ADD COLUMN {name} {sql_type}")
                    )
            connection.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS media_source_object ON media_assets(source_id, object_key)"
                )
            )

    def create(self, **values) -> dict:
        with self.sessions.begin() as session:
            asset = Asset(**values)
            session.add(asset)
            session.flush()
            return asset_dict(asset)

    def get(self, asset_id: str) -> dict | None:
        with self.sessions() as session:
            asset = session.get(Asset, asset_id)
            return asset_dict(asset) if asset else None

    def list(self, limit=100, offset=0, connected_only=False, source_id=None) -> list[dict]:
        with self.sessions() as session:
            query = select(Asset).order_by(Asset.created_at.desc()).offset(offset).limit(limit)
            if connected_only:
                query = query.where(Asset.source_id.is_not(None))
            if source_id:
                query = query.where(Asset.source_id == source_id)
            return [asset_dict(asset) for asset in session.scalars(query)]

    def transition(self, asset_id: str, status: str, error: str | None = None):
        with self.sessions.begin() as session:
            asset = session.get(Asset, asset_id)
            if asset:
                asset.status, asset.error, asset.updated_at = status, error, now()

    def claim(self, asset_id: str) -> bool:
        return self.claim_asset(asset_id) is not None

    def claim_asset(self, asset_id: str) -> dict | None:
        with self.sessions.begin() as session:
            from sqlalchemy import update

            result = session.execute(
                update(Asset)
                .where(Asset.id == asset_id, Asset.status == "queued")
                .values(status="indexing", error=None, updated_at=now())
            )
            return asset_dict(session.get(Asset, asset_id)) if result.rowcount == 1 else None

    def finish(
        self,
        asset_id: str,
        parts: list[IndexedPart],
        sha256: str | None = None,
        revision: int | None = None,
    ):
        if not parts:
            raise ValueError("No searchable content was extracted")
        for part in parts:
            if not part.embedding or not all(isfinite(v) for v in part.embedding):
                raise ValueError("Embedding must be finite and non-empty")
            if not any(part.embedding):
                raise ValueError("Embedding cannot be a zero vector")
        with self.sessions.begin() as session:
            asset = session.get(Asset, asset_id, with_for_update=True)
            if asset is None:
                raise ValueError("Asset was removed")
            if revision is not None and asset.source_revision != revision:
                return False
            session.execute(delete(Segment).where(Segment.asset_id == asset_id))
            session.add_all([Segment(asset_id=asset_id, **part.model_dump()) for part in parts])
            asset.status, asset.error, asset.part_count = "ready", None, len(parts)
            if sha256 is not None:
                asset.sha256 = sha256
            asset.updated_at = now()
        return True

    def fail(self, asset_id, revision, error):
        from sqlalchemy import update

        with self.sessions.begin() as session:
            session.execute(
                update(Asset)
                .where(Asset.id == asset_id, Asset.source_revision == revision)
                .values(status="failed", error=error, updated_at=now())
            )

    def delete(self, asset_id: str):
        with self.sessions.begin() as session:
            session.get(Asset, asset_id, with_for_update=True)
            session.execute(delete(Segment).where(Segment.asset_id == asset_id))
            session.execute(delete(Asset).where(Asset.id == asset_id))

    def pending(self, recover=False) -> list[str]:
        with self.sessions.begin() as session:
            if recover:
                from sqlalchemy import update

                session.execute(
                    update(Asset)
                    .where(Asset.status == "indexing")
                    .values(status="queued", updated_at=now())
                )
            return list(session.scalars(select(Asset.id).where(Asset.status == "queued")))

    def spaces(self, request: SearchRequest) -> list[tuple[str, str]]:
        with self.sessions() as session:
            query = select(Segment.space, Segment.model).join(Asset).where(Asset.status == "ready")
            return list(session.execute(self._filters(query, request).distinct()).tuples())

    @staticmethod
    def _filters(query, request):
        if request.connected_only:
            query = query.where(Asset.source_id.is_not(None))
        if request.source_id:
            query = query.where(Asset.source_id == request.source_id)
        if request.modalities:
            query = query.where(Asset.modality.in_(request.modalities))
        if request.entity_type:
            query = query.where(Asset.entity_type == request.entity_type)
        if request.entity_id:
            query = query.where(Asset.entity_id == request.entity_id)
        return query

    def nearest(
        self, request: SearchRequest, space: str, model: str, vector: list[float]
    ) -> list[dict]:
        with self.sessions() as session:
            query = (
                select(Segment, Asset)
                .join(Asset)
                .where(Asset.status == "ready", Segment.space == space, Segment.model == model)
            )
            query = self._filters(query, request)
            if self.engine.dialect.name == "postgresql":
                distance = Segment.embedding.cosine_distance(vector)
                results = session.execute(query.add_columns(distance).order_by(distance))
                candidates = [
                    (segment, asset, 1 - float(distance)) for segment, asset, distance in results
                ]
            else:
                candidates = []
                norm = sqrt(sum(v * v for v in vector))
                for segment, asset in session.execute(query):
                    values = segment.embedding
                    if len(values) != len(vector):
                        raise ValueError("Embedding dimensions changed; reindex the library")
                    denominator = norm * sqrt(sum(v * v for v in values))
                    score = sum(a * b for a, b in zip(vector, values, strict=True)) / denominator
                    candidates.append((segment, asset, score))
                candidates.sort(key=lambda item: (-item[2], item[1].id, item[0].id))
            return [
                {
                    "asset": asset_dict(asset),
                    "score": max(-1.0, min(1.0, score)),
                    "segment_id": segment.id,
                    "space": space,
                    "excerpt": segment.text,
                    "start": segment.start,
                    "end": segment.end,
                    "page": segment.page,
                }
                for segment, asset, score in candidates
                if score >= request.min_score
            ]

    def counts(self, connected_only=False) -> dict:
        with self.sessions() as session:
            query = select(Asset.status, func.count()).group_by(Asset.status)
            if connected_only:
                query = query.where(Asset.source_id.is_not(None))
            return {status: count for status, count in session.execute(query)}
