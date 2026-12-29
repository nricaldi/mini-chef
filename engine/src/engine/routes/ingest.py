"""Health, identity, ingestion submission, and job status endpoints."""

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status

from engine.adapters.base import UnsupportedURLError
from engine.auth import get_current_user
from engine.db import Database
from engine.models import (
    AuthMeResponse,
    HealthResponse,
    IngestRequest,
    IngestResponse,
    JobResponse,
    JobsListResponse,
    TargetType,
)
from engine.worker import JobWorker

router = APIRouter()


def _assert_idempotent_match(
    existing: JobResponse,
    canonical_source_id: str,
    target_type: TargetType,
) -> None:
    if (
        existing.canonical_source_id != canonical_source_id
        or existing.target_type != target_type
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Idempotency key was already used for a different ingest request.",
        )


@router.get("/health", response_model=HealthResponse, tags=["system"])
async def health() -> HealthResponse:
    return HealthResponse(status="ok")


@router.get("/v1/me", response_model=AuthMeResponse, tags=["auth"])
async def get_me(current_user: str = Depends(get_current_user)) -> AuthMeResponse:
    return AuthMeResponse(user=current_user)


@router.post(
    "/v1/ingest",
    response_model=IngestResponse,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["ingest"],
)
async def submit_ingest(
    body: IngestRequest,
    request: Request,
    current_user: str = Depends(get_current_user),
    idempotency_key_header: str | None = Header(default=None, alias="Idempotency-Key"),
) -> IngestResponse:
    adapter_router = request.app.state.adapter_router
    try:
        canonical_source, _ = adapter_router.resolve(body.url)
    except UnsupportedURLError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    raw_key = body.idempotency_key if body.idempotency_key is not None else idempotency_key_header
    effective_key = raw_key.strip() if raw_key and raw_key.strip() else None

    db: Database = request.app.state.db
    worker: JobWorker = request.app.state.worker

    if effective_key is not None:
        existing = db.get_job_by_idempotency_key(current_user, effective_key)
        if existing is not None:
            _assert_idempotent_match(
                existing,
                canonical_source.canonical_source_id,
                body.target_type,
            )
            return IngestResponse(
                job_id=existing.id,
                status=existing.status,
                stage=existing.stage,
            )

    job, created = db.create_job(
        source_url=canonical_source.canonical_url,
        canonical_source_id=canonical_source.canonical_source_id,
        target_type=body.target_type,
        created_by=current_user,
        idempotency_key=effective_key,
    )
    if created:
        await worker.enqueue(job.id)
    elif effective_key is not None:
        _assert_idempotent_match(
            job,
            canonical_source.canonical_source_id,
            body.target_type,
        )

    return IngestResponse(
        job_id=job.id,
        status=job.status,
        stage=job.stage,
    )


@router.get("/v1/jobs", response_model=JobsListResponse, tags=["jobs"])
async def list_jobs(
    request: Request,
    limit: int = Query(default=10, ge=1, le=100),
    _: str = Depends(get_current_user),
) -> JobsListResponse:
    db: Database = request.app.state.db
    return JobsListResponse(jobs=db.list_jobs(limit=limit))


@router.get("/v1/jobs/{job_id}", response_model=JobResponse, tags=["jobs"])
async def get_job(
    job_id: str,
    request: Request,
    _: str = Depends(get_current_user),
) -> JobResponse:
    db: Database = request.app.state.db
    job = db.get_job(job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job '{job_id}' not found",
        )
    return job
