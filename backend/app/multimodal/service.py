"""Application service; adapters are replaceable without changing routes or the planner."""

import hashlib
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import SpooledTemporaryFile, TemporaryDirectory

from app.multimodal.extraction import FORMATS, Extractor, chunks
from app.multimodal.inference import LocalInference
from app.multimodal.models import IndexedPart, SearchRequest
from app.multimodal.repository import MediaRepository
from app.multimodal.sources import SourceManager
from app.multimodal.storage import LocalStorage, MinioStorage

# Minimum cosine similarity for a hit to count in rank fusion, per embedding space.
# MiniLM text similarities below this are effectively unrelated.
_MIN_FUSION_SCORE = {"text": 0.3}


class MediaService:
    def __init__(self, settings, repository=None, inference=None, storage=None):
        self.settings = settings
        root = Path(settings.multimodal_data_dir)
        root.mkdir(parents=True, exist_ok=True)
        self.repository = repository or MediaRepository(
            settings.multimodal_database_url or f"sqlite:///{root / 'index.db'}"
        )
        self.repository.init()
        self.inference = inference or LocalInference(settings)
        if storage is not None:
            self.storage = storage
        elif settings.multimodal_storage == "minio":
            self.storage = MinioStorage(
                settings.minio_endpoint,
                settings.minio_access_key,
                settings.minio_secret_key,
                settings.minio_bucket,
                root / "cache",
                settings.minio_secure,
            )
        elif settings.multimodal_storage == "local":
            self.storage = LocalStorage(root / "objects")
        else:
            raise ValueError("MULTIMODAL_STORAGE must be local or minio")
        if settings.multimodal_queue not in ("local", "redis"):
            raise ValueError("MULTIMODAL_QUEUE must be local or redis")
        self.extractor = Extractor(self.inference, settings)
        self._executor = None
        self.sources = SourceManager(self.repository, settings, self.schedule)

    def start(self):
        if self.settings.multimodal_queue == "local":
            self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="media-index")
            for asset_id in self.repository.pending(recover=True):
                self.schedule(asset_id)
        self.sources.start()
        if self.settings.multimodal_auto_connect:
            from app.multimodal.source_models import SourceConnection

            body = SourceConnection(
                name=f"minio:{self.settings.minio_bucket}",
                endpoint=self.settings.minio_endpoint,
                access_key=self.settings.minio_access_key,
                secret_key=self.settings.minio_secret_key,
                bucket=self.settings.minio_bucket,
                prefix=self.settings.minio_prefix,
                secure=self.settings.minio_secure,
                sync_interval_seconds=self.settings.multimodal_sync_interval,
            )
            if not any(
                source["config"]["endpoint"] == body.endpoint
                and source["config"]["bucket"] == body.bucket
                and source["config"]["prefix"] == body.prefix
                for source in self.sources.repository.list()
            ):
                try:
                    self.sources.connect(body)
                except Exception as exc:  # noqa: BLE001 -- source failure must not prevent the API starting
                    config = body.model_dump(exclude={"name"})
                    config["secret_key"] = body.secret_key.get_secret_value()
                    source = self.sources.repository.save(body.name, config)
                    self.sources.repository.complete(source["id"], {}, str(exc)[:1000])

    def close(self):
        self.sources.close()
        if self._executor:
            self._executor.shutdown(wait=True)
        self.repository.engine.dispose()

    def schedule(self, asset_id: str):
        if self.settings.multimodal_queue == "redis":
            from redis import Redis
            from rq import Queue

            Queue(
                "crossquery-media", connection=Redis.from_url(self.settings.multimodal_redis_url)
            ).enqueue(
                "app.multimodal.worker.index_asset", asset_id, job_timeout=1800, failure_ttl=86400
            )
        elif self._executor is not None:
            self._executor.submit(self.process, asset_id)

    def ingest(self, name, source, entity_type=None, entity_id=None):
        name = Path(name.replace("\\", "/")).name
        suffix = Path(name).suffix.lower()
        if suffix not in FORMATS:
            raise ValueError(f"Unsupported format {suffix or '(none)'}")
        modality, mime = FORMATS[suffix]
        asset_id = uuid.uuid4().hex
        key = asset_id + suffix
        digest, size = hashlib.sha256(), 0
        with SpooledTemporaryFile(max_size=4 * 1024 * 1024) as temporary:
            while block := source.read(1024 * 1024):
                size += len(block)
                if size > self.settings.multimodal_max_upload_mb * 1024 * 1024:
                    raise OverflowError(
                        f"Upload exceeds {self.settings.multimodal_max_upload_mb} MB"
                    )
                digest.update(block)
                temporary.write(block)
            if not size:
                raise ValueError("File is empty")
            temporary.seek(0)
            self.storage.put(key, temporary)
        try:
            asset = self.repository.create(
                id=asset_id,
                name=name,
                modality=modality,
                mime_type=mime,
                object_key=key,
                source=self.storage.source(key),
                size=size,
                sha256=digest.hexdigest(),
                entity_type=entity_type or None,
                entity_id=entity_id or None,
            )
        except Exception:
            self.storage.delete(key)
            raise
        try:
            self.schedule(asset_id)
        except Exception as exc:  # noqa: BLE001 -- persist adapter/model failures for retry
            self.repository.transition(asset_id, "failed", f"Could not enqueue indexing: {exc}")
            asset = self.repository.get(asset_id)
        return self.public_asset(asset)

    def process(self, asset_id: str):
        asset = self.repository.claim_asset(asset_id)
        if asset is None:
            return
        try:
            path = self.storage_for(asset).path(asset["object_key"])
            with path.open("rb") as source:
                fingerprint = hashlib.file_digest(source, "sha256").hexdigest()
            with TemporaryDirectory(prefix="crossquery-media-") as workspace:
                extracted = self.extractor.extract(path, asset["modality"], Path(workspace))
                parts = []
                for item in extracted:
                    position = {"start": item.start, "end": item.end, "page": item.page}
                    if item.image_path:
                        parts.append(
                            IndexedPart(
                                space="clip",
                                model=self.inference.model_id("clip"),
                                embedding=self.inference.image(Path(item.image_path)),
                                **position,
                            )
                        )
                    for chunk in chunks(item.text):
                        parts.append(
                            IndexedPart(
                                space="text",
                                model=self.inference.model_id("text"),
                                text=chunk,
                                embedding=self.inference.text(chunk),
                                **position,
                            )
                        )
                self.repository.finish(
                    asset_id, parts, sha256=fingerprint, revision=asset["source_revision"]
                )
        except Exception as exc:  # noqa: BLE001 -- persist adapter/model failures for retry
            self.repository.fail(asset_id, asset["source_revision"], str(exc)[:2000])

    def storage_for(self, asset):
        return self.sources.storage(asset["source_id"]) if asset["source_id"] else self.storage

    def import_object(self, key, entity_type=None, entity_id=None):
        if not isinstance(self.storage, MinioStorage):
            raise ValueError("Configure MULTIMODAL_STORAGE=minio to import bucket objects")  # noqa: TRY004
        name = Path(key).name
        suffix = Path(name).suffix.lower()
        if suffix not in FORMATS:
            raise ValueError("Unsupported object format")
        stat = self.storage.client.stat_object(self.storage.bucket, key)
        if stat.size > self.settings.multimodal_max_upload_mb * 1024 * 1024:
            raise OverflowError("Object exceeds the configured upload size limit")
        modality, mime = FORMATS[suffix]
        asset_id = uuid.uuid4().hex
        asset = self.repository.create(
            id=asset_id,
            name=name,
            modality=modality,
            mime_type=mime,
            object_key=key,
            source=self.storage.source(key),
            size=stat.size,
            sha256="",
            managed=False,
            entity_type=entity_type,
            entity_id=entity_id,
        )
        try:
            self.schedule(asset_id)
        except Exception as exc:  # noqa: BLE001 -- persist adapter/model failures for retry
            self.repository.transition(asset_id, "failed", f"Could not enqueue indexing: {exc}")
            asset = self.repository.get(asset_id)
        return self.public_asset(asset)

    @staticmethod
    def public_asset(asset):
        return {**asset, "content_url": f"/multimodal/assets/{asset['id']}/content"}

    def retry(self, asset_id: str):
        asset = self.repository.get(asset_id)
        if not asset:
            raise KeyError(asset_id)
        if asset["status"] in ("queued", "indexing"):
            raise ValueError("Asset is already queued or indexing")
        self.repository.transition(asset_id, "queued")
        try:
            self.schedule(asset_id)
        except Exception as exc:
            self.repository.transition(asset_id, "failed", f"Could not enqueue indexing: {exc}")
            raise RuntimeError("Indexing queue is unavailable") from exc
        return self.public_asset(self.repository.get(asset_id))

    def delete(self, asset_id: str):
        asset = self.repository.get(asset_id)
        if not asset:
            raise KeyError(asset_id)
        if asset["status"] == "indexing":
            raise ValueError("Wait for indexing to finish before removing this asset")
        self.repository.delete(asset_id)
        if asset["managed"]:
            self.storage.delete(asset["object_key"])

    def search(self, request: SearchRequest, image: Path | None = None) -> dict:
        from time import perf_counter

        started = perf_counter()
        ranked = {}
        for space, model in self.repository.spaces(request):
            if image is not None and space != "clip":
                continue
            if model != self.inference.model_id(space):
                raise ValueError(
                    "The embedding model changed. Reindex existing assets before searching."
                )
            vector = (
                self.inference.image(image) if image else self.inference.text(request.query, space)
            )
            candidates = self.repository.nearest(request, space, model, vector)
            seen = set()
            for hit in candidates:
                asset_id = hit["asset"]["id"]
                if asset_id not in ranked:
                    ranked[asset_id] = {**hit, "rank_score": 0.0, "evidence": []}
                entry = ranked[asset_id]
                if len(entry["evidence"]) < 3:
                    entry["evidence"].append(
                        {k: hit[k] for k in ("space", "excerpt", "start", "end", "page", "score")}
                    )
                if hit["score"] > entry["score"]:
                    entry.update({k: v for k, v in hit.items() if k != "asset"})
                if asset_id not in seen and hit["score"] >= _MIN_FUSION_SCORE.get(space, -1.0):
                    seen.add(asset_id)
                    # Fuse ranks, rather than comparing uncalibrated CLIP and text cosine scores.
                    # Near-zero text matches (e.g. incidental OCR words) are kept as evidence
                    # but do not earn rank, so they cannot outrank strong image matches.
                    entry["rank_score"] += 1 / (60 + len(seen))
        hits = sorted(ranked.values(), key=lambda hit: (-hit["rank_score"], hit["asset"]["id"]))
        for hit in hits:
            hit["asset"] = self.public_asset(hit["asset"])
        return {
            "query": request.query,
            "hits": hits[: request.top_k],
            "elapsed_ms": round((perf_counter() - started) * 1000, 2),
        }
