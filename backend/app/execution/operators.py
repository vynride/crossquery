"""In-memory relational operators used by the executor for chained steps,
cross-store joins, and post-join transforms."""

from __future__ import annotations

from typing import Any

from app.models.plan import Aggregation, Predicate, SortKey


def resolve(row: dict[str, Any], column: str) -> tuple[Any, bool]:
    if column in row:
        return row[column], True
    matches = [key for key in row if key.endswith("." + column)]
    if len(matches) == 1:
        return row[matches[0]], True
    return None, False


def _compare(value: Any, pred: Predicate) -> bool:
    target = pred.value
    op = pred.op
    if op == "is_null":
        return value is None
    if value is None:
        return False
    try:
        if op == "eq":
            return value == target
        if op == "ne":
            return value != target
        if op == "gt":
            return value > target
        if op == "gte":
            return value >= target
        if op == "lt":
            return value < target
        if op == "lte":
            return value <= target
        if op == "in":
            values = target if isinstance(target, list) else [target]
            return value in values
        if op == "contains":
            return str(target).lower() in str(value).lower()
        if op == "starts_with":
            return str(value).lower().startswith(str(target).lower())
    except TypeError:
        return False
    return False


def _matches(row: dict[str, Any], pred: Predicate) -> bool:
    if pred.op == "and":
        return bool(pred.predicates) and all(_matches(row, child) for child in pred.predicates)
    if pred.op == "or":
        return any(_matches(row, child) for child in pred.predicates)
    if pred.op == "not":
        return len(pred.predicates) == 1 and not _matches(row, pred.predicates[0])
    if pred.column is None:
        return False
    value, found = resolve(row, pred.column)
    return found and _compare(value, pred)


def apply_filter(rows: list[dict[str, Any]], predicates: list[Predicate]) -> list[dict[str, Any]]:
    if not predicates:
        return rows
    out = []
    for row in rows:
        keep = True
        for pred in predicates:
            if not _matches(row, pred):
                keep = False
                break
        if keep:
            out.append(row)
    return out


def apply_project(rows: list[dict[str, Any]], select: list[str]) -> list[dict[str, Any]]:
    if not select:
        return rows
    out = []
    for row in rows:
        projected: dict[str, Any] = {}
        for column in select:
            value, found = resolve(row, column)
            projected[column] = value if found else None
        out.append(projected)
    return out


def apply_sort(rows: list[dict[str, Any]], keys: list[SortKey]) -> list[dict[str, Any]]:
    if not keys:
        return rows
    result = list(rows)
    for key in reversed(keys):
        result.sort(
            key=lambda row: (resolve(row, key.column)[0] is None, resolve(row, key.column)[0]),
            reverse=key.direction == "desc",
        )
    return result


def apply_limit(rows: list[dict[str, Any]], limit: int | None) -> list[dict[str, Any]]:
    return rows[:limit] if limit is not None else rows


def apply_aggregate(
    rows: list[dict[str, Any]],
    group_by: list[str],
    aggregations: list[Aggregation],
) -> list[dict[str, Any]]:
    groups: dict[tuple, list[dict[str, Any]]] = {}
    if group_by:
        for row in rows:
            key = tuple(resolve(row, column)[0] for column in group_by)
            groups.setdefault(key, []).append(row)
    else:
        groups[()] = list(rows)

    out: list[dict[str, Any]] = []
    for key, group_rows in groups.items():
        record: dict[str, Any] = dict(zip(group_by, key, strict=True))
        for agg in aggregations:
            values = [
                resolve(row, agg.column)[0]
                for row in group_rows
                if agg.column and resolve(row, agg.column)[1]
            ]
            if agg.func == "count":
                record[agg.alias] = len(group_rows) if not agg.column else len(values)
            elif not values:
                record[agg.alias] = None
            elif agg.func == "sum":
                record[agg.alias] = sum(v for v in values if isinstance(v, (int, float)))
            elif agg.func == "avg":
                numeric = [v for v in values if isinstance(v, (int, float))]
                record[agg.alias] = sum(numeric) / len(numeric) if numeric else None
            elif agg.func == "min":
                record[agg.alias] = min(values)
            elif agg.func == "max":
                record[agg.alias] = max(values)
        out.append(record)
    return out
