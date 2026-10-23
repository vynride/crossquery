import hashlib
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_media_service import FakeInference

from app.config import Settings
from app.multimodal.models import IndexedPart, SearchRequest
from app.multimodal.routes import router
from app.multimodal.service import MediaService
from app.multimodal.source_models import SourceConnection


class ExistingBucket:
    """Read-only application interface; fixture writes happen outside the application."""

    def __init__(self, root):
        self.root, self.bucket, self.client = root, "existing", self
        self.entries = {}
        self.exists = True
        self.fail_listing = False

    def seed(self, key, content, metadata=None):
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        self.entries[key] = SimpleNamespace(
            object_name=key,
            size=len(content),
            etag=hashlib.sha256(content).hexdigest(),
            metadata=metadata or {},
            last_modified="2026-10-23",
        )

    def path(self, key):
        return self.root / key

    def bucket_exists(self, bucket):
        return self.exists

    def list_objects(self, bucket, prefix="", recursive=True, start_after=None):
        for index, key in enumerate(sorted(self.entries)):
            if self.fail_listing and index == 1:
                raise RuntimeError("Connection lost during listing")
            if key.startswith(prefix) and (not start_after or key > start_after):
                yield self.entries[key]

    def stat_object(self, bucket, key):
        return self.entries[key]


@pytest.fixture
def setup(tmp_path):
    media = MediaService(
        Settings(multimodal_data_dir=str(tmp_path / "index")), inference=FakeInference()
    )
    bucket = ExistingBucket(tmp_path / "source")
    media.sources.storage_factory = lambda source: bucket
    yield media, bucket
    media.close()


def connection(**kwargs):
    return SourceConnection(
        name="minio:existing",
        endpoint="http://localhost:59000",
        bucket="existing",
        access_key="reader",
        secret_key="do-not-echo",
        prefix="claims/",
        **kwargs,
    )


def index_all(media):
    for asset in media.repository.list(200):
        if asset["status"] == "queued":
            media.process(asset["id"])


def test_discover_incremental_sync_metadata_and_read_only_disconnect(setup):
    media, bucket = setup
    bucket.seed("claims/CL-2024-00001/statement.txt", b"collision evidence")
    bucket.seed(
        "claims/policy.txt",
        b"policy evidence",
        {"x-amz-meta-entity-type": "policy", "x-amz-meta-entity-id": "POL1"},
    )
    bucket.seed("claims/ignore.exe", b"not supported")
    source = media.sources.connect(connection(), schedule=False)
    assert "secret_key" not in source and "access_key" not in source
    media.sources.sync(source["id"])
    assert media.sources.repository.get(source["id"])["summary"]["added"] == 2
    index_all(media)
    assets = media.sources.repository.objects(source["id"])
    original_id = assets["claims/CL-2024-00001/statement.txt"]["id"]
    assert assets["claims/CL-2024-00001/statement.txt"]["entity_id"] == "CL-2024-00001"
    assert assets["claims/policy.txt"]["entity_type"] == "policy"
    assert media.search(SearchRequest(query="crash", connected_only=True))["hits"]
    media.sources.sync(source["id"])
    assert media.sources.repository.get(source["id"])["summary"]["unchanged"] == 2
    bucket.seed("claims/CL-2024-00001/statement.txt", b"collision evidence updated")
    bucket.entries.pop("claims/policy.txt")
    bucket.seed("claims/new.txt", b"another collision")
    media.sources.sync(source["id"])
    summary = media.sources.repository.get(source["id"])["summary"]
    assert (summary["updated"], summary["added"], summary["removed"]) == (1, 1, 1)
    assert (
        media.sources.repository.objects(source["id"])["claims/CL-2024-00001/statement.txt"]["id"]
        == original_id
    )
    index_all(media)
    assert (
        media.repository.get(original_id)["sha256"]
        == hashlib.sha256(b"collision evidence updated").hexdigest()
    )
    media.sources.repository.disconnect(source["id"])
    assert media.repository.list() == []
    assert (
        bucket.path("claims/CL-2024-00001/statement.txt").read_bytes()
        == b"collision evidence updated"
    )


def test_partial_listing_does_not_prune_and_stale_index_job_cannot_overwrite(setup):
    media, bucket = setup
    bucket.seed("claims/a.txt", b"collision one")
    bucket.seed("claims/b.txt", b"collision two")
    source = media.sources.connect(connection(), schedule=False)
    media.sources.sync(source["id"])
    asset = media.sources.repository.objects(source["id"])["claims/a.txt"]
    snapshot = media.repository.claim_asset(asset["id"])
    bucket.seed("claims/a.txt", b"collision replacement")
    media.sources.sync(source["id"])
    assert not media.repository.finish(
        asset["id"],
        [IndexedPart(space="text", model="fake-text", embedding=[1.0, 0.0], text="obsolete")],
        revision=snapshot["source_revision"],
    )
    index_all(media)
    bucket.fail_listing = True
    media.sources.sync(source["id"])
    assert media.sources.repository.get(source["id"])["status"] == "failed"
    assert len(media.repository.list()) == 2
    assert (
        media.repository.nearest(SearchRequest(query="x"), "text", "fake-text", [1.0, 0.0])[0][
            "excerpt"
        ]
        != "obsolete"
    )


def test_connect_validation_pagination_and_redacted_api(setup):
    media, bucket = setup
    bucket.seed("claims/a.txt", b"collision")
    bucket.seed("claims/b.txt", b"collision")
    app = FastAPI()
    app.state.media_service = media
    app.include_router(router)
    with TestClient(app) as client:
        payload = connection().model_dump(mode="json")
        payload["secret_key"] = "do-not-echo"
        response = client.post("/multimodal/sources", json=payload)
        assert response.status_code == 202
        source_id = response.json()["id"]
        assert client.get("/multimodal/status").json()["storage"] == "object_stores"
        media.sources._executor.shutdown(wait=True)
        assert "do-not-echo" not in client.get("/multimodal/sources").text
        assert "reader" not in client.get("/multimodal/sources").text
        assert client.post(f"/multimodal/sources/{source_id}/test").json() == {"ok": True}
        first = client.get(f"/multimodal/sources/{source_id}/objects?limit=1").json()
        assert len(first["objects"]) == 1 and first["next_after"]
        second = client.get(
            f"/multimodal/sources/{source_id}/objects", params={"after": first["next_after"]}
        ).json()
        assert second["objects"][0]["key"] != first["objects"][0]["key"]
        assert client.get("/multimodal/sources/missing/objects").status_code == 404
    bucket.exists = False
    with pytest.raises(ValueError, match="existing bucket"):
        media.sources.connect(connection(), schedule=False)


def test_identical_keys_in_two_sources_are_isolated(setup, tmp_path):
    media, first = setup
    second = ExistingBucket(tmp_path / "second")
    first.seed("claims/a.txt", b"collision")
    second.seed("claims/a.txt", b"cookies")
    media.sources.storage_factory = lambda source: (
        second if source["config"]["endpoint"] == "other:9000" else first
    )
    one = media.sources.connect(connection(), schedule=False)
    body = connection().model_copy(update={"endpoint": "other:9000", "name": "other"})
    two = media.sources.connect(body, schedule=False)
    for source in (one, two):
        media.sources.sync(source["id"])
    index_all(media)
    hits = media.search(SearchRequest(query="cookies", source_id=two["id"]))["hits"]
    assert len(hits) == 1 and hits[0]["asset"]["source_id"] == two["id"]
    assert hits[0]["excerpt"] == "cookies"
    assert media.sources.connect(connection(), schedule=False)["id"] == one["id"]


def test_background_discovery_indexes_existing_and_new_objects(setup):
    from datetime import UTC, datetime, timedelta
    from time import monotonic, sleep

    from sqlalchemy import update

    from app.multimodal.source_repository import Source

    media, bucket = setup
    bucket.seed("claims/a.txt", b"collision")
    source = media.sources.connect(connection(), schedule=False)
    media.start()

    def wait_ready(count):
        deadline = monotonic() + 5
        while monotonic() < deadline:
            if media.repository.counts().get("ready") == count:
                return
            sleep(0.05)
        pytest.fail("Background source discovery did not complete")

    wait_ready(1)
    bucket.seed("claims/b.txt", b"collision two")
    with media.repository.sessions.begin() as session:
        session.execute(
            update(Source)
            .where(Source.id == source["id"])
            .values(last_attempt=(datetime.now(UTC) - timedelta(seconds=120)).isoformat())
        )
    wait_ready(2)


def test_existing_local_index_schema_is_migrated(tmp_path):
    from sqlalchemy import create_engine, inspect, text

    from app.multimodal.repository import MediaRepository

    url = f"sqlite:///{tmp_path}/old.db"
    engine = create_engine(url)
    columns = "id TEXT PRIMARY KEY, name TEXT, modality TEXT, mime_type TEXT, object_key TEXT, source TEXT, size INTEGER, sha256 TEXT, managed BOOLEAN, entity_type TEXT, entity_id TEXT, status TEXT, error TEXT, part_count INTEGER, created_at TEXT, updated_at TEXT"
    with engine.begin() as connection:
        connection.execute(text(f"CREATE TABLE media_assets ({columns})"))
        connection.execute(
            text("INSERT INTO media_assets(id, name, status) VALUES ('old', 'old.txt', 'ready')")
        )
    engine.dispose()
    repository = MediaRepository(url)
    repository.init()
    assert repository.get("old")["source_revision"] == 0
    assert repository.get("old")["source_id"] is None
    assert "source_etag" in {
        column["name"] for column in inspect(repository.engine).get_columns("media_assets")
    }
    repository.engine.dispose()


def test_disconnection_during_sync_request_is_reported_as_missing(setup, monkeypatch):
    media, bucket = setup
    bucket.seed("claims/a.txt", b"collision")
    source = media.sources.connect(connection(), schedule=False)
    original = media.sources.repository.get

    def get_then_disconnect(source_id):
        record = original(source_id)
        if record:
            media.sources.repository.disconnect(source_id)
        return record

    monkeypatch.setattr(media.sources.repository, "get", get_then_disconnect)
    with pytest.raises(KeyError):
        media.sources.queue_sync(source["id"])
