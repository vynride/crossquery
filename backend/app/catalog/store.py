from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, create_engine, inspect, select, text
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    relationship,
    sessionmaker,
)

from app.models.catalog import CandidateLink, CatalogFragment


class Base(DeclarativeBase):
    pass


class DataSource(Base):
    __tablename__ = "datasources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    kind: Mapped[str] = mapped_column(String(50))
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(50), default="unknown")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    entities: Mapped[list[Entity]] = relationship(
        back_populates="datasource", cascade="all, delete-orphan"
    )


class Entity(Base):
    __tablename__ = "entities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    datasource_id: Mapped[int] = mapped_column(ForeignKey("datasources.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(50), default="table")
    row_estimate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sample_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    datasource: Mapped[DataSource] = relationship(back_populates="entities")
    attributes: Mapped[list[Attribute]] = relationship(
        back_populates="entity", cascade="all, delete-orphan"
    )


class Attribute(Base):
    __tablename__ = "attributes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entities.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    data_type: Mapped[str] = mapped_column(String(100))
    nullable: Mapped[bool] = mapped_column(default=True)
    is_key_candidate: Mapped[bool] = mapped_column(default=False)
    sample_values_json: Mapped[list[Any]] = mapped_column(JSON, default=list)

    entity: Mapped[Entity] = relationship(back_populates="attributes")


class CandidateLinkRow(Base):
    __tablename__ = "candidate_links"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    left_entity: Mapped[str] = mapped_column(String(200))
    left_attribute: Mapped[str] = mapped_column(String(200))
    right_entity: Mapped[str] = mapped_column(String(200))
    right_attribute: Mapped[str] = mapped_column(String(200))
    score: Mapped[float] = mapped_column(Float)
    method: Mapped[str] = mapped_column(String(100))


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    question: Mapped[str] = mapped_column(String(2000))
    status: Mapped[str] = mapped_column(String(50), default="pending")
    plan_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    result_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    traces_json: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    planning_ms: Mapped[float] = mapped_column(Float, default=0.0)
    execution_ms: Mapped[float] = mapped_column(Float, default=0.0)
    subquery_count: Mapped[int] = mapped_column(Integer, default=0)
    total_rows: Mapped[int] = mapped_column(Integer, default=0)
    retries: Mapped[int] = mapped_column(Integer, default=0)
    valid: Mapped[bool] = mapped_column(default=False)


class CatalogStore:
    def __init__(self, url: str) -> None:
        self.engine = create_engine(url, pool_pre_ping=True, future=True)
        self._session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)

    def init_db(self) -> None:
        Base.metadata.create_all(self.engine)
        columns = {column["name"] for column in inspect(self.engine).get_columns("runs")}
        additions = {
            "result_json": "JSON",
            "traces_json": "JSON",
            "retries": "INTEGER NOT NULL DEFAULT 0",
            "valid": "BOOLEAN NOT NULL DEFAULT FALSE",
        }
        with self.engine.begin() as connection:
            for name, sql_type in additions.items():
                if name not in columns:
                    connection.execute(text(f"ALTER TABLE runs ADD COLUMN {name} {sql_type}"))

    def session(self) -> Session:
        return self._session_factory()

    # ---- datasources ----

    def list_datasources(self) -> list[DataSource]:
        with self.session() as session:
            return list(session.scalars(select(DataSource).order_by(DataSource.id)))

    def get_datasource(self, ds_id: int) -> DataSource | None:
        with self.session() as session:
            return session.get(DataSource, ds_id)

    def upsert_datasource(
        self, name: str, kind: str, config: dict[str, Any], status: str = "unknown"
    ) -> DataSource:
        with self.session() as session:
            existing = session.scalar(select(DataSource).where(DataSource.name == name))
            if existing:
                existing.kind = kind
                existing.config_json = config
                existing.status = status
                session.commit()
                return existing
            ds = DataSource(name=name, kind=kind, config_json=config, status=status)
            session.add(ds)
            session.commit()
            return ds

    def delete_datasource(self, ds_id: int) -> bool:
        with self.session() as session:
            ds = session.get(DataSource, ds_id)
            if not ds:
                return False
            session.delete(ds)
            session.commit()
            return True

    # ---- catalog ----

    def replace_catalog(self, fragments: list[CatalogFragment]) -> None:
        with self.session() as session:
            for fragment in fragments:
                ds = session.scalar(select(DataSource).where(DataSource.name == fragment.store))
                if not ds:
                    ds = DataSource(name=fragment.store, kind=fragment.kind, config_json={})
                    session.add(ds)
                    session.flush()
                session.query(Entity).filter(Entity.datasource_id == ds.id).delete()
                for entity in fragment.entities:
                    row = Entity(
                        datasource_id=ds.id,
                        name=entity.name,
                        kind=entity.kind,
                        row_estimate=entity.row_estimate,
                    )
                    session.add(row)
                    session.flush()
                    for attr in entity.attributes:
                        session.add(
                            Attribute(
                                entity_id=row.id,
                                name=attr.name,
                                data_type=attr.data_type,
                                nullable=attr.nullable,
                                is_key_candidate=attr.is_key_candidate,
                                sample_values_json=attr.sample_values,
                            )
                        )
            session.commit()

    def replace_links(self, links: list[CandidateLink]) -> None:
        with self.session() as session:
            session.query(CandidateLinkRow).delete()
            for link in links:
                session.add(
                    CandidateLinkRow(
                        left_entity=link.left_entity,
                        left_attribute=link.left_attribute,
                        right_entity=link.right_entity,
                        right_attribute=link.right_attribute,
                        score=link.score,
                        method=link.method,
                    )
                )
            session.commit()

    def get_catalog(self) -> tuple[list[CatalogFragment], list[CandidateLink]]:
        with self.session() as session:
            datasources = list(session.scalars(select(DataSource).order_by(DataSource.id)))
            fragments: list[CatalogFragment] = []
            for ds in datasources:
                entities = []
                for entity in ds.entities:
                    from app.models.catalog import AttributeInfo, EntityInfo

                    entities.append(
                        EntityInfo(
                            name=entity.name,
                            kind=entity.kind,
                            row_estimate=entity.row_estimate,
                            attributes=[
                                AttributeInfo(
                                    name=a.name,
                                    data_type=a.data_type,
                                    nullable=a.nullable,
                                    is_key_candidate=a.is_key_candidate,
                                    sample_values=a.sample_values_json or [],
                                )
                                for a in entity.attributes
                            ],
                        )
                    )
                fragments.append(
                    CatalogFragment(store=ds.name, kind=ds.kind, entities=entities)
                )
            link_rows = list(session.scalars(select(CandidateLinkRow)))
            links = [
                CandidateLink(
                    left_entity=row.left_entity,
                    left_attribute=row.left_attribute,
                    right_entity=row.right_entity,
                    right_attribute=row.right_attribute,
                    score=row.score,
                    method=row.method,
                )
                for row in link_rows
            ]
            return fragments, links

    # ---- runs ----

    def save_run(
        self,
        run_id: str,
        question: str,
        status: str,
        plan: dict[str, Any] | None,
        error: str | None,
        planning_ms: float,
        execution_ms: float,
        subquery_count: int,
        total_rows: int,
        result: dict[str, Any] | None = None,
        traces: list[dict[str, Any]] | None = None,
        retries: int = 0,
        valid: bool = False,
    ) -> None:
        with self.session() as session:
            run = Run(
                id=run_id,
                question=question,
                status=status,
                plan_json=plan,
                result_json=result,
                traces_json=traces,
                error=error,
                planning_ms=planning_ms,
                execution_ms=execution_ms,
                subquery_count=subquery_count,
                total_rows=total_rows,
                retries=retries,
                valid=valid,
            )
            session.merge(run)
            session.commit()

    def get_run(self, run_id: str) -> Run | None:
        with self.session() as session:
            return session.get(Run, run_id)

    def list_runs(self, limit: int = 50) -> list[Run]:
        with self.session() as session:
            return list(
                session.scalars(select(Run).order_by(Run.created_at.desc()).limit(limit))
            )


def dumps(value: Any) -> str:
    return json.dumps(value, default=str)
