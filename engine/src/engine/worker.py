"""Sequential background worker processing ingestion jobs with concurrency=1."""

import asyncio
import fcntl
import logging
from collections.abc import Callable
from typing import IO

from engine.adapters.router import AdapterRouter
from engine.db import Database
from engine.extractors.base import UnusableContentError
from engine.extractors.registry import ExtractorRegistry
from engine.extractors.validation import compute_recipe_status, is_usable_recipe
from engine.models import JobStage

logger = logging.getLogger(__name__)

StageTransitionHook = Callable[[str, JobStage], None]


class JobWorker:
    """Single-concurrency async queue executing ingestion jobs sequentially."""

    def __init__(
        self,
        db: Database,
        adapter_router: AdapterRouter,
        extractor_registry: ExtractorRegistry,
        *,
        on_stage_transition: StageTransitionHook | None = None,
    ) -> None:
        self.db = db
        self.adapter_router = adapter_router
        self.extractor_registry = extractor_registry
        self._on_stage_transition = on_stage_transition
        self._queue: asyncio.Queue[str] | None = None
        self._enqueued: set[str] = set()
        self._task: asyncio.Task[None] | None = None
        self._lock_file: IO[str] | None = None

    def _acquire_worker_lock(self) -> None:
        if self._lock_file is not None:
            return
        self.db.db_path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = self.db.db_path.with_suffix(".worker.lock")
        lock_file = lock_path.open("a+", encoding="utf-8")
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            lock_file.close()
            raise RuntimeError(
                "Another ingestion engine worker already owns this database."
            ) from exc
        except Exception:
            lock_file.close()
            raise
        self._lock_file = lock_file

    def _release_worker_lock(self) -> None:
        if self._lock_file is None:
            return
        lock_file = self._lock_file
        self._lock_file = None
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
        finally:
            lock_file.close()

    async def start(self) -> None:
        """Recover pending or interrupted jobs and start the sequential worker task."""
        if self._task is not None and not self._task.done():
            return

        self._acquire_worker_lock()
        try:
            self.db.init_db()
            self._queue = asyncio.Queue()
            self._enqueued.clear()

            incomplete = self.db.list_incomplete_jobs()
            for job in incomplete:
                if job.status == "running":
                    self.db.update_job(
                        job.id,
                        status="queued",
                        stage="queued",
                        error_message=None,
                    )
                await self.enqueue(job.id)

            self._task = asyncio.create_task(self._run_loop(), name="engine-job-worker")
        except Exception:
            self._queue = None
            self._enqueued.clear()
            self._release_worker_lock()
            raise

    async def stop(self) -> None:
        """Stop the worker loop cleanly."""
        if self._task is None:
            self._queue = None
            self._enqueued.clear()
            self._release_worker_lock()
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        finally:
            self._task = None
            self._queue = None
            self._enqueued.clear()
            self._release_worker_lock()

    async def enqueue(self, job_id: str) -> None:
        """Enqueue a job ID if it is not already queued or actively running."""
        if self._queue is None:
            raise RuntimeError("JobWorker is not running")
        if job_id in self._enqueued:
            return
        self._enqueued.add(job_id)
        await self._queue.put(job_id)

    async def _run_loop(self) -> None:
        queue = self._queue
        if queue is None:
            return
        while True:
            job_id = await queue.get()
            try:
                await self._process_job(job_id)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Unhandled error while processing job %s", job_id)
            finally:
                self._enqueued.discard(job_id)
                queue.task_done()

    def _record_stage(self, job_id: str, stage: JobStage, *, status: str | None = None) -> None:
        kwargs: dict[str, object] = {"stage": stage}
        if status is not None:
            kwargs["status"] = status
        self.db.update_job(job_id, **kwargs)
        if self._on_stage_transition is not None:
            self._on_stage_transition(job_id, stage)

    async def _process_job(self, job_id: str) -> None:
        job = self.db.get_job(job_id)
        if job is None:
            return
        if job.status not in {"queued", "running"}:
            return

        try:
            canonical_source, adapter = self.adapter_router.resolve(job.source_url)
            self.db.update_job(
                job_id,
                canonical_source_id=canonical_source.canonical_source_id,
                status="running",
                error_message=None,
            )

            extraction_mode = getattr(adapter, "extraction_mode", "real")
            evidence = self.db.get_evidence_by_canonical_source_id(
                canonical_source.canonical_source_id,
                extraction_mode=extraction_mode,
            )
            if evidence is None:
                async def on_stage(stage: JobStage) -> None:
                    self._record_stage(job_id, stage)

                fetched = await adapter.extract_evidence(canonical_source, on_stage)
                if fetched.extraction_mode != extraction_mode:
                    fetched = fetched.model_copy(update={"extraction_mode": extraction_mode})
                evidence = self.db.upsert_evidence(fetched)

            self._record_stage(job_id, "extracting")
            extractor = self.extractor_registry.get(job.target_type)
            payload = await extractor.extract(evidence)

            usable, reasons = is_usable_recipe(payload)
            if not usable:
                raise UnusableContentError(
                    "Extracted recipe is not usable: " + "; ".join(reasons)
                )

            item_status = compute_recipe_status(payload)
            self.db.complete_job_with_item(
                job_id=job_id,
                evidence_id=evidence.id,
                item_type=job.target_type,
                payload=payload,
                status=item_status,
                created_by=job.created_by,
            )
            if self._on_stage_transition is not None:
                self._on_stage_transition(job_id, "done")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            message = str(exc).strip() or exc.__class__.__name__
            logger.warning("Job %s failed: %s", job_id, message)
            self.db.update_job(
                job_id,
                status="failed",
                stage="failed",
                error_message=message,
            )
            if self._on_stage_transition is not None:
                self._on_stage_transition(job_id, "failed")
