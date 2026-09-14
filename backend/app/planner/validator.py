from __future__ import annotations

from typing import Any

from app.catalog.introspect import type_group, value_overlap
from app.connectors.base import BaseConnector
from app.models.catalog import CatalogFragment
from app.models.plan import Plan, Step


class ValidationError(RuntimeError):
    pass


def _split(ref: str) -> tuple[str, str]:
    alias, _, column = ref.rpartition(".")
    if not alias or not column:
        raise ValidationError(f"Invalid column reference: {ref!r}")
    return alias, column


class Validator:
    def __init__(
        self,
        fragments: list[CatalogFragment],
        connectors: dict[str, BaseConnector],
    ) -> None:
        self.connectors = connectors
        self.entities: dict[str, dict[str, dict[str, Any]]] = {}
        for fragment in fragments:
            self.entities[fragment.store] = {
                entity.name: {attr.name: attr for attr in entity.attributes}
                for entity in fragment.entities
            }

    def validate(self, plan: Plan) -> None:
        if plan.version != "1.0":
            raise ValidationError(f"Unsupported plan version: {plan.version}")
        if not plan.steps:
            raise ValidationError("Plan has no steps")

        alias_schema: dict[str, set[str]] = {}
        alias_source: dict[str, tuple[str, str]] = {}

        for step in self._topological(plan):
            self._validate_step(step, alias_schema, alias_source)

        for join in plan.joins:
            left_alias, left_col = _split(join.left)
            right_alias, right_col = _split(join.right)
            if left_alias not in alias_schema:
                raise ValidationError(f"Join left alias {left_alias!r} is not produced by any step")
            if right_alias not in alias_schema:
                raise ValidationError(f"Join right alias {right_alias!r} is not produced by any step")
            if not self._has_column(alias_schema[left_alias], left_col):
                raise ValidationError(f"Join left column {left_col!r} not in {left_alias!r}")
            if not self._has_column(alias_schema[right_alias], right_col):
                raise ValidationError(f"Join right column {right_col!r} not in {right_alias!r}")
            self._check_join_keys(alias_source, left_alias, left_col, right_alias, right_col)
            alias_schema[join.produces] = self._qualify_schema(
                left_alias, alias_schema[left_alias]
            ) | self._qualify_schema(right_alias, alias_schema[right_alias])

    def _validate_step(
        self,
        step: Step,
        alias_schema: dict[str, set[str]],
        alias_source: dict[str, tuple[str, str]],
    ) -> None:
        connector = self.connectors.get(step.store)
        if connector is None:
            raise ValidationError(f"Unknown store {step.store!r}")
        if step.op not in connector.capabilities():
            raise ValidationError(f"Store {step.store!r} does not support op {step.op!r}")

        if step.depends_on:
            schema: set[str] = set()
            for dep in step.depends_on:
                if dep not in alias_schema:
                    raise ValidationError(f"Step {step.id!r} depends on unknown alias {dep!r}")
                schema |= alias_schema[dep]
            missing = [ref for ref in self._refs(step) if not self._has_column(schema, ref)]
            if missing:
                raise ValidationError(f"Step {step.id!r} references unknown columns: {missing}")
            alias_schema[step.produces] = set(step.select) if step.select else schema
            return

        attrs = self.entities.get(step.store, {}).get(step.entity)
        if attrs is None:
            raise ValidationError(f"Unknown entity {step.entity!r} in store {step.store!r}")
        attr_names = set(attrs)
        missing = [ref for ref in self._refs(step) if ref not in attr_names]
        if missing:
            raise ValidationError(
                f"Step {step.id!r} references unknown columns in {step.entity!r}: {missing}"
            )
        if step.op in ("aggregate", "group_by"):
            schema = set(step.params.group_by) | {agg.alias for agg in step.params.aggregations}
        elif step.select:
            schema = set(step.select)
        else:
            schema = attr_names
        alias_schema[step.produces] = schema
        alias_source[step.produces] = (step.store, step.entity)

    def _check_join_keys(
        self,
        alias_source: dict[str, tuple[str, str]],
        left_alias: str,
        left_col: str,
        right_alias: str,
        right_col: str,
    ) -> None:
        if left_alias not in alias_source or right_alias not in alias_source:
            return
        left_store, left_entity = alias_source[left_alias]
        right_store, right_entity = alias_source[right_alias]
        left_attr = self.entities.get(left_store, {}).get(left_entity, {}).get(left_col)
        right_attr = self.entities.get(right_store, {}).get(right_entity, {}).get(right_col)
        if left_attr is None or right_attr is None:
            return
        if type_group(left_attr.data_type) != type_group(right_attr.data_type):
            raise ValidationError(
                f"Join key type mismatch: {left_alias}.{left_col} "
                f"({left_attr.data_type}) vs {right_alias}.{right_col} ({right_attr.data_type})"
            )
        if left_attr.sample_values and right_attr.sample_values:
            overlap = value_overlap(left_attr.sample_values, right_attr.sample_values)
            if overlap == 0.0:
                raise ValidationError(
                    f"Join keys {left_alias}.{left_col} and {right_alias}.{right_col} "
                    "have no overlapping sampled values"
                )

    @staticmethod
    def _qualify_schema(alias: str, schema: set[str]) -> set[str]:
        return {c if "." in c else f"{alias}.{c}" for c in schema}

    def _has_column(self, schema: set[str], column: str) -> bool:
        if column in schema:
            return True
        return len([key for key in schema if key.endswith("." + column)]) == 1

    def _refs(self, step: Step) -> list[str]:
        refs: list[str] = []
        refs += [pred.column for pred in step.params.where]
        refs += [key.column for key in step.params.sort]
        refs += list(step.params.group_by)
        refs += [agg.column for agg in step.params.aggregations if agg.column]
        refs += list(step.select)
        return [ref.split(".")[-1] for ref in refs]

    def _topological(self, plan: Plan) -> list[Step]:
        pending = {step.id: step for step in plan.steps}
        done: set[str] = set()
        ordered: list[Step] = []
        while pending:
            progressed = False
            for step_id, step in list(pending.items()):
                if all(dep in done or dep not in pending for dep in step.depends_on):
                    ordered.append(step)
                    done.add(step_id)
                    del pending[step_id]
                    progressed = True
            if not progressed:
                raise ValidationError("Cyclic or dangling dependency in plan steps")
        return ordered
