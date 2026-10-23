import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_media_service import FakeInference

from app.config import Settings
from app.multimodal.routes import router
from app.multimodal.service import MediaService


@pytest.fixture
def setup(tmp_path):
    media = MediaService(Settings(multimodal_data_dir=str(tmp_path)), inference=FakeInference())
    app = FastAPI()
    app.state.media_service = media
    app.include_router(router)
    with TestClient(app) as client:
        yield client, media
    media.close()


def test_complete_http_lifecycle_and_range(setup):
    client, media = setup
    response = client.post(
        "/multimodal/assets",
        files={"file": ("statement.txt", b"The collision")},
        data={"entity_type": "claim", "entity_id": "CL-1"},
    )
    assert response.status_code == 202
    asset = response.json()
    media.process(asset["id"])
    assert client.get(f"/multimodal/assets/{asset['id']}").json()["status"] == "ready"
    assert client.get("/multimodal/assets").json()["counts"]["ready"] == 1
    hits = client.post("/multimodal/search", json={"query": "crash", "entity_id": "CL-1"}).json()[
        "hits"
    ]
    assert hits[0]["asset"]["id"] == asset["id"]
    content = client.get(asset["content_url"], headers={"Range": "bytes=0-2"})
    assert content.status_code == 206 and content.content == b"The"
    assert client.post(f"/multimodal/assets/{asset['id']}/reindex").status_code == 202
    assert client.post(f"/multimodal/assets/{asset['id']}/reindex").status_code == 409
    media.process(asset["id"])
    assert client.delete(f"/multimodal/assets/{asset['id']}").status_code == 200
    assert client.get(asset["content_url"]).status_code == 404


def test_api_rejects_bad_input(setup):
    client, _ = setup
    assert client.post("/multimodal/search", json={"query": " "}).status_code == 422
    assert client.post("/multimodal/search", json={"query": "x", "top_k": 0}).status_code == 422
    assert client.post("/multimodal/assets", files={"file": ("app.exe", b"x")}).status_code == 400
    assert (
        client.post("/multimodal/search/image", files={"file": ("a.png", b"bad")}).status_code
        == 400
    )
    assert client.get("/multimodal/status").status_code == 200


def test_retrieval_evaluation(setup):
    client, media = setup
    asset = client.post("/multimodal/assets", files={"file": ("report.txt", b"collision")}).json()
    media.process(asset["id"])
    response = client.post(
        "/multimodal/evaluation",
        json={"cases": [{"query": "crash", "top_k": 1, "relevant_asset_ids": [asset["id"]]}]},
    )
    assert response.status_code == 200
    assert response.json()["summary"]["recall_at_k"] == 1
    assert response.json()["summary"]["precision_at_k"] == 1
