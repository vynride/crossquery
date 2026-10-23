from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from minio.error import S3Error
from pydantic import BaseModel, Field
from urllib3.exceptions import HTTPError

from app.multimodal.evaluation import RetrievalCase, evaluate
from app.multimodal.extraction import FORMATS
from app.multimodal.models import SearchRequest
from app.multimodal.source_models import SourceConnection

router = APIRouter(prefix="/multimodal", tags=["multimodal"])


class ObjectImport(BaseModel):
    object_key: str = Field(min_length=1, max_length=1024)
    entity_type: str | None = Field(default=None, max_length=80)
    entity_id: str | None = Field(default=None, max_length=200)


@router.post("/import", status_code=202)
def import_object(request: Request, body: ObjectImport):
    try:
        return service(request).import_object(body.object_key, body.entity_type, body.entity_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except OverflowError as exc:
        raise HTTPException(413, str(exc)) from exc


def service(request: Request):
    return request.app.state.media_service


def require_asset(media, asset_id):
    asset = media.repository.get(asset_id)
    if asset is None:
        raise HTTPException(404, "Asset not found")
    return asset


@router.get("/status")
def status(request: Request):
    media = service(request)
    registered = media.sources.repository.list()
    return {
        "counts": media.repository.counts(connected_only=True),
        "source_count": len(registered),
        "storage": "object_stores" if registered else "not_connected",
        "cache_storage": "local",
        "queue": media.settings.multimodal_queue,
        "vector_backend": media.repository.engine.dialect.name,
        "models": {
            "text": media.settings.multimodal_text_model,
            "image": media.settings.multimodal_clip_model,
            "audio": media.settings.multimodal_whisper_model,
        },
        "formats": sorted(FORMATS),
        "max_upload_mb": media.settings.multimodal_max_upload_mb,
    }


@router.post("/assets", status_code=202, deprecated=True)
def upload(
    request: Request,
    file: Annotated[UploadFile, File()],
    entity_type: Annotated[str | None, Form(max_length=80)] = None,
    entity_id: Annotated[str | None, Form(max_length=200)] = None,
):
    try:
        return service(request).ingest(file.filename or "upload", file.file, entity_type, entity_id)
    except OverflowError as exc:
        raise HTTPException(413, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    finally:
        file.file.close()


@router.get("/assets")
def assets(
    request: Request,
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
    connected_only: bool = False,
    source_id: str | None = None,
):
    media = service(request)
    return {
        "assets": [
            media.public_asset(asset)
            for asset in media.repository.list(limit, offset, connected_only, source_id)
        ],
        "counts": media.repository.counts(connected_only),
    }


@router.get("/assets/{asset_id}")
def asset(request: Request, asset_id: str):
    media = service(request)
    return media.public_asset(require_asset(media, asset_id))


@router.get("/assets/{asset_id}/content")
def content(request: Request, asset_id: str):
    media = service(request)
    asset = require_asset(media, asset_id)
    try:
        path = media.storage_for(asset).path(asset["object_key"])
    except (FileNotFoundError, KeyError) as exc:
        raise HTTPException(404, "Source file is unavailable") from exc
    except S3Error as exc:
        raise HTTPException(
            404 if exc.code in ("NoSuchKey", "NoSuchBucket") else 503,
            "Source object is unavailable",
        ) from exc
    if not path.is_file():
        raise HTTPException(404, "Source file is unavailable")
    # FileResponse supports HTTP Range for video and audio seeking.
    return FileResponse(
        path,
        media_type=asset["mime_type"],
        filename=asset["name"],
        content_disposition_type="inline",
    )


@router.post("/assets/{asset_id}/reindex", status_code=202)
def reindex(request: Request, asset_id: str):
    try:
        return service(request).retry(asset_id)
    except KeyError as exc:
        raise HTTPException(404, "Asset not found") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.delete("/assets/{asset_id}")
def remove(request: Request, asset_id: str):
    try:
        service(request).delete(asset_id)
        return {"deleted": True}
    except KeyError as exc:
        raise HTTPException(404, "Asset not found") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/search")
def search(request: Request, body: SearchRequest):
    try:
        return service(request).search(body)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.post("/search/image")
def image_search(
    request: Request,
    file: Annotated[UploadFile, File()],
    top_k: Annotated[int, Form(ge=1, le=50)] = 10,
    connected_only: Annotated[bool, Form()] = False,
    source_id: Annotated[str | None, Form()] = None,
):
    from PIL import Image, UnidentifiedImageError

    try:
        with TemporaryDirectory(prefix="crossquery-query-") as temporary:
            path = Path(temporary) / "query.png"
            data = file.file.read(10 * 1024 * 1024 + 1)
            if len(data) > 10 * 1024 * 1024:
                raise HTTPException(413, "Query image exceeds 10 MB")
            path.write_bytes(data)
            try:
                with Image.open(path) as image:
                    image.verify()
            except (UnidentifiedImageError, OSError) as exc:
                raise HTTPException(400, "Query file must be a valid image") from exc
            return service(request).search(
                SearchRequest(
                    query="Similar image",
                    top_k=top_k,
                    connected_only=connected_only,
                    source_id=source_id,
                ),
                path,
            )
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc
    finally:
        file.file.close()


class EvaluationRequest(BaseModel):
    cases: list[RetrievalCase] = Field(min_length=1, max_length=100)


@router.post("/evaluation")
def evaluation(request: Request, body: EvaluationRequest):
    try:
        return evaluate(service(request), body.cases)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc


@contextmanager
def source_errors():
    try:
        yield
    except KeyError as exc:
        raise HTTPException(404, "Source not found") from exc
    except ValueError as exc:
        raise HTTPException(409 if "Wait for" in str(exc) else 400, str(exc)) from exc
    except (S3Error, HTTPError, OSError) as exc:
        raise HTTPException(503, f"Object store connection failed: {exc}") from exc


@router.get("/sources")
def sources(request: Request):
    manager = service(request).sources
    return [manager.public(source) for source in manager.repository.list()]


@router.post("/sources", status_code=202)
def connect_source(request: Request, body: SourceConnection):
    with source_errors():
        return service(request).sources.connect(body)


@router.post("/sources/{source_id}/test")
def test_source(request: Request, source_id: str):
    with source_errors():
        return service(request).sources.test(source_id)


@router.post("/sources/{source_id}/sync", status_code=202)
def sync_source(request: Request, source_id: str):
    with source_errors():
        return service(request).sources.queue_sync(source_id)


@router.get("/sources/{source_id}/objects")
def source_objects(
    request: Request,
    source_id: str,
    limit: int = Query(100, ge=1, le=200),
    after: str | None = None,
):
    with source_errors():
        return service(request).sources.browse(source_id, limit, after)


@router.delete("/sources/{source_id}")
def disconnect_source(request: Request, source_id: str):
    with source_errors():
        service(request).sources.repository.disconnect(source_id)
        return {"disconnected": True}
