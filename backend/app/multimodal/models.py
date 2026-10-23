from typing import Literal

from pydantic import BaseModel, Field, model_validator

Modality = Literal["image", "audio", "video", "document"]


class SearchRequest(BaseModel):
    source_id: str | None = None
    connected_only: bool = False
    query: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=10, ge=1, le=50)
    modalities: list[Modality] = Field(default_factory=list)
    entity_type: str | None = Field(default=None, max_length=80)
    entity_id: str | None = Field(default=None, max_length=200)
    min_score: float = Field(default=0.0, ge=-1, le=1)

    @model_validator(mode="after")
    def check_query(self):
        self.query = self.query.strip()
        if not self.query:
            raise ValueError("Query cannot be blank")
        return self


class ExtractedPart(BaseModel):
    text: str = ""
    image_path: str | None = None
    start: float | None = None
    end: float | None = None
    page: int | None = None


class IndexedPart(BaseModel):
    space: str
    model: str
    embedding: list[float]
    text: str = ""
    start: float | None = None
    end: float | None = None
    page: int | None = None
