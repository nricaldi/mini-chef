"""FastAPI application factory and module-level ASGI entrypoint."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from engine.adapters.router import AdapterRouter
from engine.config import Settings
from engine.db import Database
from engine.extractors.registry import ExtractorRegistry
from engine.routes import ingest, items
from engine.worker import JobWorker

_RESERVED_EXACT_PATHS = frozenset({"v1", "health", "docs", "redoc", "openapi.json"})


def _is_reserved_path(path: str) -> bool:
    normalized = path.lstrip("/")
    if not normalized:
        return False
    first_segment = normalized.split("/", 1)[0]
    return first_segment in _RESERVED_EXACT_PATHS


def _mount_static_spa(app: FastAPI, static_root: Path) -> None:
    index_file = static_root / "index.html"

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str) -> FileResponse:
        if _is_reserved_path(full_path):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")

        if full_path:
            candidate = (static_root / full_path).resolve()
            if candidate.is_relative_to(static_root) and candidate.is_file():
                return FileResponse(candidate)

        if index_file.is_file():
            return FileResponse(index_file)
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")


def create_app(
    settings: Settings | None = None,
    *,
    adapter_router: AdapterRouter | None = None,
    extractor_registry: ExtractorRegistry | None = None,
) -> FastAPI:
    """Create and configure the standalone Mini Chef ingestion engine app."""
    resolved_settings = settings or Settings()
    db = Database(resolved_settings.db_path)
    resolved_adapters = adapter_router or AdapterRouter.from_settings(resolved_settings)
    resolved_extractors = extractor_registry or ExtractorRegistry.from_settings(resolved_settings)
    worker = JobWorker(
        db=db,
        adapter_router=resolved_adapters,
        extractor_registry=resolved_extractors,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        resolved_settings.validate_startup()
        db.init_db()
        await worker.start()
        try:
            yield
        finally:
            await worker.stop()

    app = FastAPI(
        title="Mini Chef Ingestion Engine",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings
    app.state.db = db
    app.state.adapter_router = resolved_adapters
    app.state.extractor_registry = resolved_extractors
    app.state.worker = worker

    origins = resolved_settings.cors_origins_list
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    app.include_router(ingest.router)
    app.include_router(items.router)

    static_root = resolved_settings.static_dir_path
    if static_root is not None and static_root.is_dir():
        _mount_static_spa(app, static_root)

    return app


app = create_app()
