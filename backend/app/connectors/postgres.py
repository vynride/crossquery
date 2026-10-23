from __future__ import annotations

import time
from datetime import date, datetime
from decimal import Decimal
from typing import Any, ClassVar

from sqlalchemy import (
    MetaData,
    Table,
    and_,
    not_,
    or_,
    create_engine,
    func,
    inspect,
    select,
)
from sqlalchemy.engine import Engine

from app.connectors.base import BaseConnector, ConnectorError
from app.models.catalog import AttributeInfo, CatalogFragment, EntityInfo
from app.models.plan import Predicate, Step
from app.models.results import QueryResult

_KEY_HINTS = ("_id", "_no", "_key", "id", "code", "email")


def _json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    if isinstance(value, list):
        return [_json_safe(v) for v in value]
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    return value


class PostgresConnector(BaseConnector):
    kind = "postgres"
    capabilities_set: ClassVar[set[str]] = {
        "scan", "filter", "project", "sort", "limit", "aggregate", "group_by"
    }

    def __init__(self, name: str, config: dict[str, Any] | None = None) -> None:
        super().__init__(name, config)
        self._engine: Engine | None = None

    @property
    def engine(self) -> Engine:
        if self._engine is None:
            url = self.config.get("url")
            if not url:
                url = (
                    f"postgresql+psycopg://{self.config['user']}:{self.config['password']}"
                    f"@{self.config['host']}:{self.config['port']}/{self.config['db']}"
                )
            self._engine = create_engine(url, pool_pre_ping=True, future=True)
        return self._engine

    def test_connection(self) -> bool:
        try:
            with self.engine.connect() as conn:
                conn.exec_driver_sql("SELECT 1")
            return True
        except Exception:  # noqa: BLE001
            return False

    def introspect(self) -> CatalogFragment:
        insp = inspect(self.engine)
        entities: list[EntityInfo] = []
        with self.engine.connect() as conn:
            for table in insp.get_table_names(schema="public"):
                pk = insp.get_pk_constraint(table, schema="public").get(
                    "constrained_columns", []
                )
                cols = insp.get_columns(table, schema="public")
                attributes: list[AttributeInfo] = []
                for col in cols:
                    name = col["name"]
                    samples = self._sample_values(conn, table, name)
                    attributes.append(
                        AttributeInfo(
                            name=name,
                            data_type=str(col["type"]),
                            nullable=bool(col.get("nullable", True)),
                            is_key_candidate=name in pk
                            or any(h in name.lower() for h in _KEY_HINTS),
                            sample_values=samples,
                        )
                    )
                entities.append(
                    EntityInfo(
                        name=table,
                        kind="table",
                        row_estimate=self._row_estimate(conn, table),
                        attributes=attributes,
                    )
                )
        return CatalogFragment(store=self.name, kind=self.kind, entities=entities)

    def _row_estimate(self, conn: Any, table: str) -> int | None:
        row = conn.exec_driver_sql(
            "SELECT reltuples::bigint FROM pg_class WHERE relname = %s", (table,)
        ).fetchone()
        return int(row[0]) if row and row[0] is not None else None

    def _sample_values(self, conn: Any, table: str, column: str) -> list[Any]:
        quote = self.engine.dialect.identifier_preparer.quote
        sql = (
            f"SELECT DISTINCT {quote(column)} FROM {quote(table)} "
            f"WHERE {quote(column)} IS NOT NULL LIMIT 100"
        )
        try:
            rows = conn.exec_driver_sql(sql).fetchall()
        except Exception:  # noqa: BLE001
            return []
        return [_json_safe(value) for (value,) in rows]

    def _table(self, entity: str) -> Table:
        meta = MetaData()
        return Table(entity, meta, autoload_with=self.engine, schema="public")

    def _predicate(self, table: Table, pred: Predicate) -> Any:
        op = pred.op
        value = pred.value
        if op == "and":
            return and_(*(self._predicate(table, child) for child in pred.predicates))
        if op == "or":
            return or_(*(self._predicate(table, child) for child in pred.predicates))
        if op == "not":
            return not_(self._predicate(table, pred.predicates[0]))
        if pred.column is None:
            raise ConnectorError(f"Predicate {op!r} requires a column")
        col = table.c[pred.column]
        if op == "eq":
            return col == value
        if op == "ne":
            return col != value
        if op == "gt":
            return col > value
        if op == "gte":
            return col >= value
        if op == "lt":
            return col < value
        if op == "lte":
            return col <= value
        if op == "in":
            values = value if isinstance(value, list) else [value]
            return col.in_(values)
        if op == "contains":
            return col.ilike(f"%{value}%")
        if op == "starts_with":
            return col.ilike(f"{value}%")
        if op == "is_null":
            return col.is_(None)
        raise ConnectorError(f"Unsupported predicate op: {op}")

    def _build_statement(self, step: Step) -> Any:
        table = self._table(step.entity)
        params = step.params

        if step.op in ("aggregate", "group_by"):
            cols = [table.c[name] for name in params.group_by]
            aggs = []
            for agg in params.aggregations:
                target = table.c[agg.column] if agg.column else None
                fn = getattr(func, agg.func)
                aggs.append((fn(target) if target is not None else fn()).label(agg.alias))
            stmt = select(*cols, *aggs)
            if params.group_by:
                stmt = stmt.group_by(*cols)
        else:
            columns = [table.c[name] for name in step.select] if step.select else [table]
            stmt = select(*columns)

        if params.where:
            stmt = stmt.where(and_(*[self._predicate(table, p) for p in params.where]))
        if params.sort:
            order = [
                table.c[key.column].desc() if key.direction == "desc" else table.c[key.column].asc()
                for key in params.sort
            ]
            stmt = stmt.order_by(*order)
        if params.limit is not None:
            stmt = stmt.limit(params.limit)
        return stmt

    def explain(self, step: Step) -> str:
        stmt = self._build_statement(step)
        return str(stmt.compile(self.engine, compile_kwargs={"literal_binds": True}))

    def fetch(self, step: Step) -> QueryResult:
        stmt = self._build_statement(step)
        started = time.perf_counter()
        with self.engine.connect() as conn:
            result = conn.execute(stmt)
            columns = list(result.keys())
            rows = [dict(zip(columns, row, strict=True)) for row in result.fetchall()]
        elapsed = (time.perf_counter() - started) * 1000
        rows = [{key: _json_safe(value) for key, value in row.items()} for row in rows]
        native = str(stmt.compile(self.engine, compile_kwargs={"literal_binds": True}))
        return QueryResult(
            columns=columns,
            rows=rows,
            row_count=len(rows),
            native_query=native,
            elapsed_ms=elapsed,
        )
