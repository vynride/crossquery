"""Source configuration and incremental object discovery in the same index database."""

from __future__ import annotations

import hashlib
import uuid

from sqlalchemy import JSON, String, delete, select, update
from sqlalchemy.orm import Mapped, mapped_column

from app.multimodal.repository import Asset, Base, Segment, asset_dict, now


class Source(Base):
    __tablename__ = "media_sources"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    identity: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    config: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(default="connected")
    error: Mapped[str | None]
    last_sync: Mapped[str | None]
    last_attempt: Mapped[str | None]
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[str] = mapped_column(default=now)


def source_dict(source):
    return {column.name: getattr(source, column.name) for column in Source.__table__.columns}


class SourceRepository:
    def __init__(self, repository):
        self.repository = repository
        self.sessions = repository.sessions

    def list(self):
        with self.sessions() as session:
            return [
                source_dict(source)
                for source in session.scalars(select(Source).order_by(Source.created_at))
            ]

    def get(self, source_id):
        with self.sessions() as session:
            source = session.get(Source, source_id)
            return source_dict(source) if source else None

    def save(self, name, config):
        identity = hashlib.sha256(
            f"{config['secure']}:{config['endpoint']}/{config['bucket']}/{config['prefix']}".encode()
        ).hexdigest()
        with self.sessions.begin() as session:
            source = session.scalar(
                select(Source).where(Source.identity == identity).with_for_update()
            )
            if source and source.status == "syncing":
                raise ValueError("Wait for the current bucket sync to finish")
            if source is None:
                source = Source(id=uuid.uuid4().hex, identity=identity, name=name, config=config)
                session.add(source)
            else:
                source.name, source.config, source.status, source.error = (
                    name,
                    config,
                    "connected",
                    None,
                )
            session.flush()
            return source_dict(source)

    def claim(self, source_id):
        with self.sessions.begin() as session:
            return (
                session.execute(
                    update(Source)
                    .where(Source.id == source_id, Source.status != "syncing")
                    .values(status="syncing", error=None, last_attempt=now())
                ).rowcount
                == 1
            )

    def recover(self):
        with self.sessions.begin() as session:
            session.execute(
                update(Source).where(Source.status == "syncing").values(status="connected")
            )

    def complete(self, source_id, summary, error=None):
        with self.sessions.begin() as session:
            values = {
                "status": "failed" if error else "connected",
                "summary": summary,
                "error": error,
            }
            if not error:
                values["last_sync"] = now()
            session.execute(update(Source).where(Source.id == source_id).values(**values))

    def objects(self, source_id):
        with self.sessions() as session:
            return {
                asset.object_key: asset_dict(asset)
                for asset in session.scalars(select(Asset).where(Asset.source_id == source_id))
            }

    def discover(self, source_id, key, revision, **values):
        with self.sessions.begin() as session:
            asset = session.scalar(
                select(Asset)
                .where(Asset.source_id == source_id, Asset.object_key == key)
                .with_for_update()
            )
            if asset is None:
                asset = Asset(
                    id=uuid.uuid4().hex,
                    source_id=source_id,
                    object_key=key,
                    managed=False,
                    sha256="",
                    source_etag=revision,
                    source_revision=1,
                    **values,
                )
                session.add(asset)
                change = "added"
            elif (
                asset.source_etag != revision
                or asset.entity_id != values.get("entity_id")
                or asset.entity_type != values.get("entity_type")
            ):
                for name, value in values.items():
                    setattr(asset, name, value)
                asset.source_etag, asset.status, asset.error = revision, "queued", None
                asset.source_revision += 1
                asset.updated_at = now()
                change = "updated"
            else:
                return asset.id, "unchanged"
            session.flush()
            return asset.id, change

    def prune(self, source_id, present_keys):
        with self.sessions() as session:
            existing = list(session.scalars(select(Asset).where(Asset.source_id == source_id)))
        removed = 0
        for asset in existing:
            if asset.object_key not in present_keys:
                self.repository.delete(asset.id)
                removed += 1
        return removed

    def disconnect(self, source_id):
        with self.sessions.begin() as session:
            source = session.get(Source, source_id, with_for_update=True)
            if source is None:
                raise KeyError(source_id)
            if source.status == "syncing":
                raise ValueError("Wait for the bucket sync to finish")
            ids = list(
                session.scalars(
                    select(Asset.id).where(Asset.source_id == source_id).with_for_update()
                )
            )
            if ids:
                session.execute(delete(Segment).where(Segment.asset_id.in_(ids)))
                session.execute(delete(Asset).where(Asset.id.in_(ids)))
            session.delete(source)
