"""RQ entry point: rq worker crossquery-media --worker-class rq.worker.SimpleWorker."""

from functools import lru_cache

from app.config import get_settings
from app.multimodal.service import MediaService


@lru_cache
def service():
    return MediaService(get_settings())


def index_asset(asset_id: str):
    service().process(asset_id)
