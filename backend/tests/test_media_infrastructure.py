"""Opt-in integration tests against the multimodal Compose profile."""

import os
import uuid
from io import BytesIO

import pytest
from test_media_repository import add
from test_media_service import FakeInference

from app.config import Settings
from app.multimodal.models import SearchRequest
from app.multimodal.repository import MediaRepository
from app.multimodal.service import MediaService
from app.multimodal.storage import MinioStorage

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_MEDIA_INFRA") != "1",
    reason="Set RUN_MEDIA_INFRA=1 with the multimodal Compose profile",
)


def test_real_pgvector_filters_and_cosine():
    import psycopg
    from psycopg import sql

    database = "media_test_" + uuid.uuid4().hex
    admin_url = "postgresql://crossquery:crossquery@localhost:55433/postgres"
    with psycopg.connect(admin_url, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
    repository = MediaRepository(
        f"postgresql+psycopg://crossquery:crossquery@localhost:55433/{database}"
    )
    try:
        repository.init()
        add(repository)
        add(repository, "b", "CL-2", [0.0, 1.0])
        result = repository.nearest(
            SearchRequest(query="x", entity_id="CL-1"), "text", "test", [1.0, 0.0]
        )
        assert result[0]["asset"]["id"] == "a"
        assert result[0]["score"] == pytest.approx(1)
    finally:
        repository.engine.dispose()
        with psycopg.connect(admin_url, autocommit=True) as connection:
            connection.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(database)))


def test_real_minio_import_keeps_original_and_redis_worker(tmp_path, monkeypatch):
    from redis import Redis
    from rq import Queue, SimpleWorker

    from app.multimodal import worker

    settings = Settings(multimodal_data_dir=str(tmp_path), multimodal_queue="redis")
    bucket = "media-test-" + uuid.uuid4().hex
    storage = MinioStorage(
        settings.minio_endpoint,
        settings.minio_access_key,
        settings.minio_secret_key,
        bucket,
        tmp_path / "cache",
    )
    storage.client.make_bucket(bucket)
    media = MediaService(settings, storage=storage, inference=FakeInference())
    monkeypatch.setattr(worker, "service", lambda: media)
    connection = Redis.from_url(settings.multimodal_redis_url)
    queue = Queue("crossquery-media", connection=connection)
    # Use a dedicated Redis DB so integration tests never consume the user's indexing jobs.
    connection = Redis.from_url(settings.multimodal_redis_url.replace("/0", "/15"))
    settings.multimodal_redis_url = settings.multimodal_redis_url.replace("/0", "/15")
    queue = Queue("crossquery-media", connection=connection)
    imported_key = "claims/CL-1/statement.txt"
    try:
        storage.client.put_object(bucket, imported_key, BytesIO(b"collision evidence"), length=18)
        imported = media.import_object(imported_key, "claim", "CL-1")
        uploaded = media.ingest("report.txt", BytesIO(b"collision evidence"))
        SimpleWorker([queue], connection=connection).work(burst=True)
        assert media.repository.get(uploaded["id"])["status"] == "ready"
        assert media.repository.get(imported["id"])["status"] == "ready"
        import hashlib

        assert (
            media.repository.get(imported["id"])["sha256"]
            == hashlib.sha256(b"collision evidence").hexdigest()
        )
        assert media.search(SearchRequest(query="crash"))["hits"]
        media.delete(imported["id"])
        assert storage.client.stat_object(bucket, imported_key).size == 18
        media.delete(uploaded["id"])
    finally:
        for item in storage.client.list_objects(bucket, recursive=True):
            storage.client.remove_object(bucket, item.object_name)
        storage.client.remove_bucket(bucket)
        # Only clear the dedicated test queue's keys.
        queue.empty()
        media.close()


def test_minio_source_with_read_only_credentials(tmp_path):
    from minio import Minio
    from minio.credentials import StaticProvider
    from minio.error import S3Error
    from minio.minioadmin import MinioAdmin

    from app.multimodal.source_models import SourceConnection

    settings = Settings(multimodal_data_dir=str(tmp_path))
    admin = MinioAdmin(
        endpoint=settings.minio_endpoint,
        secure=False,
        credentials=StaticProvider(settings.minio_access_key, settings.minio_secret_key),
    )
    owner = Minio(
        settings.minio_endpoint,
        access_key=settings.minio_access_key,
        secret_key=settings.minio_secret_key,
        secure=False,
    )
    bucket, user, password = (
        "source-test-" + uuid.uuid4().hex,
        "reader-" + uuid.uuid4().hex,
        uuid.uuid4().hex,
    )
    policy = "policy-" + uuid.uuid4().hex
    media = MediaService(settings, inference=FakeInference())
    owner.make_bucket(bucket)
    try:
        owner.put_object(
            bucket, "claims/CL-2024-00001/statement.txt", BytesIO(b"collision evidence"), 18
        )
        admin.user_add(user, password)
        admin.policy_add(
            policy,
            policy={
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Action": ["s3:ListBucket", "s3:GetBucketLocation"],
                        "Resource": [f"arn:aws:s3:::{bucket}"],
                    },
                    {
                        "Effect": "Allow",
                        "Action": ["s3:GetObject"],
                        "Resource": [f"arn:aws:s3:::{bucket}/*"],
                    },
                ],
            },
        )
        admin.attach_policy([policy], user=user)
        source = media.sources.connect(
            SourceConnection(
                name="Existing read-only source",
                endpoint=settings.minio_endpoint,
                bucket=bucket,
                access_key=user,
                secret_key=password,
                prefix="claims/",
            ),
            schedule=False,
        )
        media.sources.sync(source["id"])
        asset = media.repository.list()[0]
        media.process(asset["id"])
        assert media.repository.get(asset["id"])["status"] == "ready"
        assert media.search(SearchRequest(query="crash", connected_only=True))["hits"]
        reader = media.sources.storage(source["id"]).client
        with pytest.raises(S3Error):
            reader.put_object(bucket, "should-not-exist.txt", BytesIO(b"x"), 1)
        owner.put_object(
            bucket, "claims/CL-2024-00001/statement.txt", BytesIO(b"collision evidence updated"), 26
        )
        media.sources.sync(source["id"])
        assert media.sources.repository.get(source["id"])["summary"]["updated"] == 1
        owner.remove_object(bucket, "claims/CL-2024-00001/statement.txt")
        media.sources.sync(source["id"])
        assert media.repository.list() == []
        media.sources.repository.disconnect(source["id"])
    finally:
        media.close()
        admin.user_remove(user)
        admin.policy_remove(policy)
        for item in owner.list_objects(bucket, recursive=True):
            owner.remove_object(bucket, item.object_name)
        owner.remove_bucket(bucket)
