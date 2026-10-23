from io import BytesIO

import pytest

from app.multimodal.extraction import chunks
from app.multimodal.models import IndexedPart, SearchRequest
from app.multimodal.repository import MediaRepository
from app.multimodal.storage import LocalStorage


@pytest.fixture
def repository(tmp_path):
    repository = MediaRepository(f"sqlite:///{tmp_path}/index.db")
    repository.init()
    return repository


def add(repository, identity="a", entity="CL-1", vector=None):
    repository.create(
        id=identity,
        name="evidence.txt",
        modality="document",
        mime_type="text/plain",
        object_key=identity,
        source="local://a",
        size=1,
        sha256="abc",
        entity_type="claim",
        entity_id=entity,
    )
    repository.finish(
        identity,
        [
            IndexedPart(
                space="text", model="test", embedding=vector or [1.0, 0.0], text="Accident evidence"
            )
        ],
    )


def test_restart_search_filters_and_replacement(repository):
    add(repository)
    add(repository, "b", "CL-2", [0.0, 1.0])
    reopened = MediaRepository(str(repository.engine.url))
    request = SearchRequest(query="accident", entity_id="CL-1")
    assert reopened.nearest(request, "text", "test", [1.0, 0.0])[0]["asset"]["id"] == "a"
    repository.finish("a", [IndexedPart(space="text", model="test", embedding=[0.0, 1.0])])
    assert repository.nearest(request, "text", "test", [1.0, 0.0])[0]["score"] == 0
    repository.delete("a")
    assert repository.nearest(request, "text", "test", [1.0, 0.0]) == []


def test_job_claim_and_failed_index_preserve_existing_vectors(repository):
    add(repository)
    repository.transition("a", "queued")
    assert repository.claim("a")
    assert not repository.claim("a")
    with pytest.raises(ValueError):
        repository.finish("a", [IndexedPart(space="text", model="test", embedding=[float("nan")])])
    assert repository.pending(recover=True) == ["a"]


def test_storage_and_chunk_overlap(tmp_path):
    storage = LocalStorage(tmp_path)
    storage.put("evidence.txt", BytesIO(b"hello"))
    assert storage.path("evidence.txt").read_bytes() == b"hello"
    with pytest.raises(ValueError):
        storage.path("../secret")
    values = chunks("x" * 1000)
    assert len(values[0]) == 800 and len(values[1]) == 300
    storage.delete("evidence.txt")
    assert not storage.path("evidence.txt").exists()


def test_empty_search_rejected():
    with pytest.raises(ValueError):
        SearchRequest(query="  ")
