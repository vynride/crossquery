"""Catalog introspection and embedding-free entity linking.

Candidate cross-store links are proposed deterministically from normalized
attribute names, type compatibility, and sampled-value overlap. The LLM planner
then selects/confirms which links to use.
"""

from __future__ import annotations

import re
from itertools import combinations

from app.connectors.base import BaseConnector
from app.models.catalog import CandidateLink, CatalogFragment

_NUMERIC = ("int", "serial", "numeric", "decimal", "real", "double", "float", "money")
_STRING = ("char", "text", "string", "uuid", "varchar", "object")
_DATETIME = ("timestamp", "date", "time")
_BOOL = ("bool",)

_STOPWORDS = {"id", "no", "num", "number", "key", "code", "the", "of"}


def type_group(data_type: str) -> str:
    t = data_type.lower()
    if any(k in t for k in _NUMERIC):
        return "numeric"
    if any(k in t for k in _DATETIME):
        return "datetime"
    if any(k in t for k in _BOOL):
        return "boolean"
    if any(k in t for k in _STRING):
        return "string"
    return "other"


def normalize_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def name_tokens(name: str) -> set[str]:
    parts = re.split(r"[^a-zA-Z0-9]+|_|(?<=[a-z])(?=[A-Z])", name)
    return {p.lower() for p in parts if p and p.lower() not in _STOPWORDS}


def name_similarity(a: str, b: str) -> float:
    na, nb = normalize_name(a), normalize_name(b)
    if na == nb:
        return 1.0
    if na.endswith(nb) or nb.endswith(na):
        return 0.75
    ta, tb = name_tokens(a), name_tokens(b)
    if ta and tb:
        overlap = len(ta & tb) / len(ta | tb)
        if overlap > 0:
            return 0.4 + 0.4 * overlap
    return 0.0


def value_overlap(a: list, b: list) -> float:
    sa = {str(v).strip().lower() for v in a if v is not None}
    sb = {str(v).strip().lower() for v in b if v is not None}
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def compute_candidate_links(fragments: list[CatalogFragment]) -> list[CandidateLink]:
    attributes = []
    for fragment in fragments:
        for entity in fragment.entities:
            for attr in entity.attributes:
                attributes.append((fragment.store, entity.name, attr))

    links: list[CandidateLink] = []
    for (store_a, entity_a, attr_a), (store_b, entity_b, attr_b) in combinations(attributes, 2):
        if store_a == store_b:
            continue
        if type_group(attr_a.data_type) != type_group(attr_b.data_type):
            continue
        if type_group(attr_a.data_type) == "other":
            continue
        sim = name_similarity(attr_a.name, attr_b.name)
        overlap = value_overlap(attr_a.sample_values, attr_b.sample_values)
        if attr_a.sample_values and attr_b.sample_values:
            score = 0.6 * sim + 0.4 * overlap
        else:
            score = sim * 0.7
        if score >= 0.5:
            links.append(
                CandidateLink(
                    left_entity=f"{store_a}.{entity_a}",
                    left_attribute=attr_a.name,
                    right_entity=f"{store_b}.{entity_b}",
                    right_attribute=attr_b.name,
                    score=round(score, 3),
                    method="name+type+values",
                )
            )
    links.sort(key=lambda link: link.score, reverse=True)
    return links


def refresh_catalog(store, connectors: list[BaseConnector]) -> tuple[int, int]:
    fragments = [connector.introspect() for connector in connectors]
    store.replace_catalog(fragments)
    links = compute_candidate_links(fragments)
    store.replace_links(links)
    return len(fragments), len(links)
