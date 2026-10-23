from typing import Any, Literal

from pydantic import BaseModel, Field


class AttributeInfo(BaseModel):
    name: str
    data_type: str
    nullable: bool = True
    is_key_candidate: bool = False
    sample_values: list[Any] = Field(default_factory=list)


class EntityInfo(BaseModel):
    name: str
    kind: Literal["table", "collection", "media"] = "table"
    row_estimate: int | None = None
    attributes: list[AttributeInfo] = Field(default_factory=list)


class CatalogFragment(BaseModel):
    store: str
    kind: str
    entities: list[EntityInfo] = Field(default_factory=list)


class CandidateLink(BaseModel):
    left_entity: str
    left_attribute: str
    right_entity: str
    right_attribute: str
    score: float
    method: str


class DataSourceInfo(BaseModel):
    id: int
    name: str
    kind: str
    status: str = "unknown"
    config: dict[str, Any] = Field(default_factory=dict)
