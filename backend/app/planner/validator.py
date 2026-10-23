from __future__ import annotations

from typing import Any

from app.catalog.introspect import type_group, value_overlap
from app.connectors.base import BaseConnector
from app.models.catalog import CatalogFragment
from app.models.plan import (
    Join,
    Plan,
    Step,
    contributing_aliases,
    produced_aliases,
    split_ref,
)


class ValidationError(RuntimeError):
    pass


def _split_checked(ref: str) -> tuple[str, str]:
    alias, column = split_ref(ref)
    if not alias or not column:
        raise ValidationError(f"Invalid column reference: {ref!r}")
    return alias, column


def topological_order(deps: dict[str, list[str]]) -> list[str]:
    """Order nodes so every dependency precedes its dependents."""
    pending = {node: list(children) for node, children in deps.items()}
    done: set[str] = set()
    order: list[str] = []
    while pending:
        progressed = False
        for node, children in list(pending.items()):
            if all(child in done for child in children):
                order.append(node)
                done.add(node)
                del pending[node]
                progressed = True
        if not progressed:
            raise ValidationError(f"Cyclic or unknown dependency among: {sorted(pending)}")
    return order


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

        all_aliases = sorted(produced_aliases(plan))
        nodes: dict[str, tuple[str, Any]] = {}
        deps: dict[str, list[str]] = {}
        for step in plan.steps:
            nodes[step.produces] = ("step", step)
            deps[step.produces] = list(step.depends_on)
        for join in plan.joins:
            nodes[join.produces] = ("join", join)
            deps[join.produces] = [_split_checked(join.left)[0], _split_checked(join.right)[0]]

        alias_schema: dict[str, set[str]] = {}
        alias_source: dict[str, tuple[str, str]] = {}
        for alias in topological_order(deps):
            kind, node = nodes[alias]
            if kind == "step":
                self._validate_step(node, alias_schema, alias_source, all_aliases)
            else:
                self._validate_join(node, alias_schema, alias_source)

        missing = produced_aliases(plan) - contributing_aliases(plan)
        if missing:
            raise ValidationError(
                f"These outputs are not part of the final result: {sorted(missing)}. "
                "Chain joins through their `produces` aliases so every source contributes "
                "to the answer (a later join must use an earlier join's `produces` alias)."
            )

    def _validate_step(
        self,
        step: Step,
        alias_schema: dict[str, set[str]],
        alias_source: dict[str, tuple[str, str]],
        all_aliases: list[str],
    ) -> None:
        connector = self.connectors.get(step.store)
        if connector is None:
            raise ValidationError(f"Unknown store {step.store!r}")
        if step.op not in connector.capabilities():
            raise ValidationError(f"Store {step.store!r} does not support op {step.op!r}")

        if step.op == "semantic_search":
            if step.params.semantic is None or step.depends_on:
                raise ValidationError("semantic_search requires params.semantic and no depends_on")
            if (step.params.where or step.params.sort or step.params.limit is not None
                    or step.params.group_by or step.params.aggregations):
                raise ValidationError("Use params.semantic filters and top_k for semantic_search")

        if step.depends_on:
            schema: set[str] = set()
            for dep in step.depends_on:
                if dep not in alias_schema:
                    raise ValidationError(
                        f"Step {step.id!r} depends_on {dep!r}, which is not the `produces` "
                        "alias of any upstream step or join. depends_on must list `produces` "
                        f"aliases, not step ids. Known aliases: {all_aliases}."
                    )
                schema |= alias_schema[dep]
            missing = [ref for ref in self._refs(step) if not self._has_column(schema, ref)]
            if missing:
                raise ValidationError(
                    f"Step {step.id!r} references unknown columns: {missing}"
                )
            if step.op in ("aggregate", "group_by"):
                out_schema = set(step.params.group_by) | {
                    agg.alias for agg in step.params.aggregations
                }
            elif step.select:
                out_schema = set(step.select)
            else:
                out_schema = schema
            alias_schema[step.produces] = out_schema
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

    def _validate_join(
        self,
        join: Join,
        alias_schema: dict[str, set[str]],
        alias_source: dict[str, tuple[str, str]],
    ) -> None:
        left_alias, left_col = _split_checked(join.left)
        right_alias, right_col = _split_checked(join.right)
        for alias, column, side in (
            (left_alias, left_col, "left"),
            (right_alias, right_col, "right"),
        ):
            if alias not in alias_schema:
                raise ValidationError(
                    f"Join {side} alias {alias!r} is not produced by any step or join"
                )
            if not self._has_column(alias_schema[alias], column):
                raise ValidationError(f"Join {side} column {column!r} not in {alias!r}")
        self._check_join_keys(alias_source, left_alias, left_col, right_alias, right_col)
        schema = self._qualify_schema(
            left_alias, alias_schema[left_alias]
        ) | self._qualify_schema(right_alias, alias_schema[right_alias])
        if left_col == right_col:
            schema = {c for c in schema if not c.endswith("." + left_col)} | {left_col}
        alias_schema[join.produces] = schema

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
        # Only enforce value overlap when both samples are large enough to be
        # meaningful; small samples can miss the intersection by chance.
        if min(len(left_attr.sample_values), len(right_attr.sample_values)) >= 20:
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
        def predicate_refs(pred):
            if pred.op in ("and", "or", "not"):
                if not pred.predicates or (pred.op == "not" and len(pred.predicates) != 1):
                    raise ValidationError(f"Invalid {pred.op} predicate arity")
                return [ref for child in pred.predicates for ref in predicate_refs(child)]
            if pred.column is None:
                raise ValidationError(f"Predicate {pred.op!r} requires a column")
            return [pred.column]

        refs += [ref for pred in step.params.where for ref in predicate_refs(pred)]
        refs += [key.column for key in step.params.sort]
        refs += list(step.params.group_by)
        refs += [agg.column for agg in step.params.aggregations if agg.column]
        refs += list(step.select)
        return [ref.split(".")[-1] for ref in refs]
