from __future__ import annotations

import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router
from app.catalog.store import CatalogStore
from app.config import get_settings
from app.connectors.registry import ensure_defaults
from app.multimodal.routes import router as media_router
from app.multimodal.service import MediaService
from app.pipeline import Pipeline, RunManager
from app.planner.llm import LLMClient


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    store = CatalogStore(settings.catalog_database_url)
    store.init_db()
    ensure_defaults(store)

    llm = LLMClient(settings)
    media_service = MediaService(settings)
    media_service.start()
    pipeline = Pipeline(store, llm, media_service)
    run_manager = RunManager(pipeline)

    app.state.settings = settings
    app.state.store = store
    app.state.llm = llm
    app.state.pipeline = pipeline
    app.state.run_manager = run_manager
    app.state.media_service = media_service

    fragments, _ = store.get_catalog()
    if not any(fragment.entities for fragment in fragments):
        threading.Thread(target=pipeline.refresh_catalog, daemon=True).start()

    try:
        yield
    finally:
        media_service.close()


app = FastAPI(title="CrossQuery", version="0.1.0", lifespan=lifespan)

settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
app.include_router(media_router)
