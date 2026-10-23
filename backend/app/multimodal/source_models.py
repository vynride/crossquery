"""Connection settings for existing S3-compatible object stores."""

from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, SecretStr, model_validator


class SourceConnection(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    kind: Literal["minio", "s3"] = "minio"
    endpoint: str = Field(min_length=1, max_length=512)
    access_key: str = Field(min_length=1, max_length=256)
    secret_key: SecretStr
    bucket: str = Field(min_length=1, max_length=255)
    prefix: str = Field(default="", max_length=1024)
    secure: bool = False
    sync_interval_seconds: int = Field(default=60, ge=10, le=86400)

    @model_validator(mode="after")
    def normalize(self):
        self.name = self.name.strip()
        self.endpoint = self.endpoint.strip().rstrip("/")
        if "://" in self.endpoint:
            url = urlsplit(self.endpoint)
            if url.scheme not in ("http", "https") or url.path or url.username or url.password:
                raise ValueError("Endpoint must be a host and optional port, or an HTTP(S) origin")
            self.secure = url.scheme == "https"
            self.endpoint = url.netloc
        if not self.name or not self.endpoint or not self.secret_key.get_secret_value():
            raise ValueError("Name, endpoint and credentials are required")
        if "/" in self.endpoint:
            raise ValueError("Put the bucket name in the bucket field")
        return self
