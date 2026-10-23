"""Read-only bucket discovery, automatic incremental sync, and source resolution."""

import hashlib
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from itertools import islice
from pathlib import Path
from threading import Event, Thread

from app.multimodal.extraction import FORMATS
from app.multimodal.source_models import SourceConnection
from app.multimodal.source_repository import SourceRepository
from app.multimodal.storage import MinioStorage


class SourceManager:
    def __init__(self, repository, settings, schedule_index, storage_factory=None):
        self.repository = SourceRepository(repository)
        self.settings, self.schedule_index = settings, schedule_index
        self.storage_factory = storage_factory
        self._executor = None
        self._stop = Event()
        self._thread = None

    @staticmethod
    def public(source):
        config = {
            key: value
            for key, value in source["config"].items()
            if key not in ("access_key", "secret_key")
        }
        return {
            key: value
            for key, value in {**source, **config}.items()
            if key not in ("config", "identity")
        }

    def storage(self, source_id):
        source = self.repository.get(source_id)
        if not source:
            raise KeyError(source_id)
        if self.storage_factory:
            return self.storage_factory(source)
        config = source["config"]
        return MinioStorage(
            config["endpoint"],
            config["access_key"],
            config["secret_key"],
            config["bucket"],
            Path(self.settings.multimodal_data_dir) / "cache" / source_id,
            config["secure"],
        )

    def connect(self, body: SourceConnection, schedule=True):
        config = body.model_dump(exclude={"name"})
        config["secret_key"] = body.secret_key.get_secret_value()
        temporary = {"id": "connection-test", "config": config}
        if self.storage_factory:
            storage = self.storage_factory(temporary)
        else:
            storage = MinioStorage(
                config["endpoint"],
                config["access_key"],
                config["secret_key"],
                config["bucket"],
                Path(self.settings.multimodal_data_dir) / "cache" / "connection-test",
                config["secure"],
            )
        self._test(storage, config["prefix"])
        source = self.repository.save(body.name, config)
        if schedule:
            self.queue_sync(source["id"])
            source = self.repository.get(source["id"])
        return self.public(source)

    @staticmethod
    def _test(storage, prefix):
        if not storage.client.bucket_exists(storage.bucket):
            raise ValueError("Bucket does not exist; connect an existing bucket")
        # Verifies ListBucket access even when the configured prefix is empty.
        next(iter(storage.client.list_objects(storage.bucket, prefix=prefix, recursive=True)), None)

    def test(self, source_id):
        source = self.repository.get(source_id)
        if not source:
            raise KeyError(source_id)
        self._test(self.storage(source_id), source["config"]["prefix"])
        return {"ok": True}

    def start(self):
        self.repository.recover()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="bucket-sync")

        def poll():
            while not self._stop.is_set():
                for source in self.repository.list():
                    last = source["last_attempt"] or source["last_sync"]
                    elapsed = (
                        (datetime.now(UTC) - datetime.fromisoformat(last)).total_seconds()
                        if last
                        else float("inf")
                    )
                    if (
                        source["status"] != "syncing"
                        and elapsed >= source["config"]["sync_interval_seconds"]
                    ):
                        try:
                            self.queue_sync(source["id"])
                        except KeyError:
                            # A concurrent disconnect must not stop discovery for other sources.
                            continue
                self._stop.wait(2)

        self._thread = Thread(target=poll, daemon=True, name="bucket-discovery")
        self._thread.start()

    def close(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        if self._executor:
            self._executor.shutdown(wait=True)

    def queue_sync(self, source_id):
        if self.repository.get(source_id) is None:
            raise KeyError(source_id)
        if self.repository.claim(source_id):
            if self._executor is None:
                self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="bucket-sync")
            self._executor.submit(self.sync, source_id, True)
        source = self.repository.get(source_id)
        if source is None:
            raise KeyError(source_id)
        return self.public(source)

    @staticmethod
    def entity(key, metadata):
        metadata = {name.lower(): str(value) for name, value in metadata.items()}
        entity_type = metadata.get("x-amz-meta-entity-type")
        entity_id = metadata.get("x-amz-meta-entity-id")
        claim = metadata.get("x-amz-meta-claim-no") or metadata.get("x-amz-meta-claim_no")
        match = re.search(r"(?i)\bCL-\d{4}-\d+\b", key)
        if not entity_id and (claim or match):
            return "claim", claim or match.group(0).upper()
        return entity_type, entity_id

    def sync(self, source_id, claimed=False):
        if not claimed and not self.repository.claim(source_id):
            return
        summary = dict.fromkeys(
            ("discovered", "added", "updated", "unchanged", "removed", "skipped"), 0
        )
        try:
            source = self.repository.get(source_id)
            storage = self.storage(source_id)
            present = set()
            for obj in storage.client.list_objects(
                storage.bucket, prefix=source["config"]["prefix"], recursive=True
            ):
                key = obj.object_name
                summary["discovered"] += 1
                suffix = Path(key).suffix.lower()
                if (
                    suffix not in FORMATS
                    or obj.size > self.settings.multimodal_max_upload_mb * 1024 * 1024
                    or obj.size == 0
                ):
                    summary["skipped"] += 1
                    continue
                present.add(key)
                stat = storage.client.stat_object(storage.bucket, key)
                entity_type, entity_id = self.entity(key, stat.metadata or {})
                token = hashlib.sha256(
                    f"{stat.etag}:{stat.size}:{stat.last_modified}".encode()
                ).hexdigest()
                modality, mime = FORMATS[suffix]
                asset_id, change = self.repository.discover(
                    source_id,
                    key,
                    token,
                    name=Path(key).name,
                    modality=modality,
                    mime_type=mime,
                    source=f"{source['config']['kind']}://{source['config']['endpoint']}/{storage.bucket}/{key}",
                    size=stat.size,
                    entity_type=entity_type,
                    entity_id=entity_id,
                )
                summary[change] += 1
                if change != "unchanged":
                    try:
                        self.schedule_index(asset_id)
                    except Exception as exc:  # noqa: BLE001 -- expose queue failures in persistent job state
                        self.repository.repository.transition(asset_id, "failed", str(exc)[:1000])
            # Only prune after a complete listing. Failed or partial scans never remove evidence.
            summary["removed"] = self.repository.prune(source_id, present)
            self.repository.complete(source_id, summary)
        except Exception as exc:  # noqa: BLE001 -- keep discovery worker alive and surface source errors
            self.repository.complete(source_id, summary, str(exc)[:1500])

    def browse(self, source_id, limit=100, after=None):
        source = self.repository.get(source_id)
        if not source:
            raise KeyError(source_id)
        storage = self.storage(source_id)
        indexed = self.repository.objects(source_id)
        iterator = storage.client.list_objects(
            storage.bucket, prefix=source["config"]["prefix"], recursive=True, start_after=after
        )
        values = list(islice(iterator, limit + 1))
        objects = []
        for obj in values[:limit]:
            record = indexed.get(obj.object_name)
            supported = Path(obj.object_name).suffix.lower() in FORMATS
            objects.append(
                {
                    "key": obj.object_name,
                    "size": obj.size,
                    "supported": supported,
                    "status": record["status"]
                    if record
                    else "not_indexed"
                    if supported
                    else "unsupported",
                    "asset_id": record["id"] if record else None,
                }
            )
        return {
            "objects": objects,
            "next_after": values[limit - 1].object_name if len(values) > limit else None,
        }
