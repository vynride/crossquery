from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # "openai" (any OpenAI-compatible endpoint) or "bedrock" (Amazon Bedrock Converse API).
    llm_provider: str = "openai"
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-5.6"
    llm_max_tokens: int = 8192

    # Bedrock auth: either a Bedrock API key (bearer token) or IAM credentials. Anything left
    # blank falls back to the standard AWS credential chain (env vars, ~/.aws, instance role).
    aws_region: str = "us-west-2"
    aws_bearer_token_bedrock: str = ""
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    aws_session_token: str = ""

    catalog_database_url: str = "postgresql+psycopg://insurance:insurance@localhost:55432/catalog"

    src_pg_host: str = "localhost"
    src_pg_port: int = 55432
    src_pg_db: str = "insurance"
    src_pg_user: str = "insurance"
    src_pg_password: str = "insurance"

    src_mongo_uri: str = "mongodb://localhost:27018"
    src_mongo_db: str = "insurance"

    backend_host: str = "0.0.0.0"
    backend_port: int = 8000
    cors_origins: str = "http://localhost:3001"

    multimodal_data_dir: str = str(Path(__file__).resolve().parents[2] / "data/multimodal")
    multimodal_database_url: str = ""
    multimodal_model_dir: str = str(Path(__file__).resolve().parents[2] / "data/models")
    multimodal_text_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    multimodal_clip_model: str = "sentence-transformers/clip-ViT-B-32"
    multimodal_whisper_model: str = "tiny.en"
    multimodal_cpu_threads: int = 2
    multimodal_ocr: bool = True
    multimodal_max_upload_mb: int = 100
    multimodal_max_duration: int = 600
    multimodal_frame_interval: float = 5.0
    multimodal_max_frames: int = 32
    multimodal_storage: str = "local"
    multimodal_queue: str = "local"
    multimodal_redis_url: str = "redis://localhost:56379/0"
    minio_endpoint: str = "localhost:59000"
    minio_access_key: str = "crossquery"
    minio_secret_key: str = "crossquery-local-dev"
    minio_bucket: str = "crossquery-media"
    minio_secure: bool = False
    minio_prefix: str = ""
    multimodal_auto_connect: bool = False
    multimodal_sync_interval: int = 60

    @property
    def src_pg_url(self) -> str:
        return (
            f"postgresql+psycopg://{self.src_pg_user}:{self.src_pg_password}"
            f"@{self.src_pg_host}:{self.src_pg_port}/{self.src_pg_db}"
        )

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
