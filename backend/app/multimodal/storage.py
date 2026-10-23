"""Object storage adapters and a local cache for connected bucket objects."""

import hashlib
import os
import shutil
import uuid
from pathlib import Path
from typing import BinaryIO, Protocol


class ObjectStorage(Protocol):
    def put(self, key: str, source: BinaryIO) -> str: ...
    def path(self, key: str) -> Path: ...
    def delete(self, key: str) -> None: ...
    def source(self, key: str) -> str: ...


class LocalStorage:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if path.parent != self.root:
            raise ValueError("Invalid object key")
        return path

    def put(self, key: str, source: BinaryIO) -> str:
        target = self.path(key)
        temporary = target.with_name(f".{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("wb") as destination:
                shutil.copyfileobj(source, destination)
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        return key

    def delete(self, key: str) -> None:
        self.path(key).unlink(missing_ok=True)

    def source(self, key: str) -> str:
        return f"local://{key}"


class MinioStorage:
    def __init__(
        self,
        endpoint: str,
        access_key: str,
        secret_key: str,
        bucket: str,
        cache: Path,
        secure: bool = False,
    ):
        from minio import Minio
        from urllib3 import PoolManager
        from urllib3.util import Retry, Timeout

        self.client = Minio(
            endpoint,
            access_key=access_key,
            secret_key=secret_key,
            secure=secure,
            http_client=PoolManager(
                timeout=Timeout(connect=3, read=15), retries=Retry(total=1, backoff_factor=0.2)
            ),
        )
        self.bucket = bucket
        self.cache = LocalStorage(cache)

    def put(self, key: str, source: BinaryIO) -> str:
        self.cache.path(key)  # Validate before sending to the object store.
        self.client.put_object(self.bucket, key, source, length=-1, part_size=5 * 1024 * 1024)
        return key

    def path(self, key: str) -> Path:
        metadata = self.client.stat_object(self.bucket, key)
        cache_key = hashlib.sha256(f"{key}:{metadata.etag}".encode()).hexdigest() + Path(key).suffix
        target = self.cache.path(cache_key)
        if not target.exists():
            temporary = target.with_name(f".{uuid.uuid4().hex}.tmp")
            try:
                self.client.fget_object(self.bucket, key, str(temporary))
                os.replace(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)
        return target

    def delete(self, key: str) -> None:
        target = self.path(key)
        self.client.remove_object(self.bucket, key)
        target.unlink(missing_ok=True)

    def source(self, key: str) -> str:
        return f"minio://{self.bucket}/{key}"
