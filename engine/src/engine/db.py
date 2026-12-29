"""SQLite + FTS5 persistence layer for evidence, items, revisions, and jobs."""

import sqlite3
import threading
import unicodedata
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from engine.models import (
    EvidenceRecord,
    ItemDetail,
    ItemStatus,
    ItemSummary,
    JobResponse,
    JobStage,
    JobStatus,
    RecipePayload,
    TargetType,
)

_UNSET: Any = object()
_SCHEMA_VERSION = 2


def utc_now_iso() -> str:
    """Return a UTC ISO-8601 timestamp with microsecond precision and trailing Z."""
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def build_search_text(payload: RecipePayload) -> str:
    """Flatten searchable recipe fields (ingredients, preparations, tools, tags)."""
    parts: list[str] = []
    for ingredient in payload.ingredients:
        if ingredient.item.strip():
            parts.append(ingredient.item.strip())
        if ingredient.preparation and ingredient.preparation.strip():
            parts.append(ingredient.preparation.strip())
    for tool in payload.tools:
        if tool.strip():
            parts.append(tool.strip())
    for step in payload.steps:
        if step.tool and step.tool.strip():
            parts.append(step.tool.strip())
    for tag in payload.tags:
        if tag.strip():
            parts.append(tag.strip())
    return " ".join(parts)


def build_fts_query(raw_query: str) -> str | None:
    """Tokenize user input into a safe FTS5 prefix-match query string."""
    normalized = unicodedata.normalize("NFC", raw_query)
    tokens: list[str] = []
    current: list[str] = []
    for ch in normalized:
        if ch.isalnum() or unicodedata.category(ch) in ("Mn", "Mc"):
            current.append(ch)
        elif current:
            token = "".join(current)
            if any(c.isalnum() for c in token):
                tokens.append(token)
            current = []
    if current:
        token = "".join(current)
        if any(c.isalnum() for c in token):
            tokens.append(token)
    if not tokens:
        return None
    return " ".join(f'"{token}"*' for token in tokens)


def _row_to_evidence(row: sqlite3.Row) -> EvidenceRecord:
    return EvidenceRecord(
        id=row["id"],
        canonical_source_id=row["canonical_source_id"],
        platform=row["platform"],
        extraction_mode=row["extraction_mode"],
        source_url=row["source_url"],
        title=row["title"],
        description=row["description"],
        transcript=row["transcript"],
        ocr_text=row["ocr_text"],
        thumbnail_url=row["thumbnail_url"],
        created_at=row["created_at"],
    )


def _row_to_job(row: sqlite3.Row) -> JobResponse:
    return JobResponse(
        id=row["id"],
        source_url=row["source_url"],
        canonical_source_id=row["canonical_source_id"],
        target_type=row["target_type"],
        status=row["status"],
        stage=row["stage"],
        item_id=row["item_id"],
        error_message=row["error_message"],
        created_by=row["created_by"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_item_detail(row: sqlite3.Row) -> ItemDetail:
    payload = RecipePayload.model_validate_json(row["payload_json"])
    return ItemDetail(
        id=row["id"],
        type=row["type"],
        title=row["title"],
        summary=row["summary"],
        status=row["status"],
        payload=payload,
        source_url=row["source_url"],
        thumbnail_url=row["thumbnail_url"],
        created_by=row["created_by"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_item_summary(row: sqlite3.Row) -> ItemSummary:
    payload = RecipePayload.model_validate_json(row["payload_json"])
    return ItemSummary(
        id=row["id"],
        type=row["type"],
        title=row["title"],
        summary=row["summary"],
        status=row["status"],
        source_url=row["source_url"],
        thumbnail_url=row["thumbnail_url"],
        ingredient_count=len(payload.ingredients),
        step_count=len(payload.steps),
        tags=list(payload.tags),
        created_by=row["created_by"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class Database:
    """Thread-safe SQLite database wrapper managing schema and FTS5 sync."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._lock = threading.RLock()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys=ON;")
            conn.execute("PRAGMA busy_timeout=5000;")
            with conn:
                yield conn
        finally:
            conn.close()

    def init_db(self) -> None:
        """Create database directory, enable WAL mode, and ensure all tables exist."""
        with self._lock:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            with self._connect() as conn:
                conn.execute("PRAGMA journal_mode=WAL;")
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS evidence (
                        id TEXT PRIMARY KEY,
                        canonical_source_id TEXT NOT NULL,
                        platform TEXT NOT NULL,
                        extraction_mode TEXT NOT NULL DEFAULT 'real',
                        source_url TEXT NOT NULL,
                        title TEXT NOT NULL DEFAULT '',
                        description TEXT NOT NULL DEFAULT '',
                        transcript TEXT NOT NULL DEFAULT '',
                        ocr_text TEXT NOT NULL DEFAULT '',
                        thumbnail_url TEXT,
                        created_at TEXT NOT NULL,
                        UNIQUE(canonical_source_id, extraction_mode)
                    );

                    CREATE TABLE IF NOT EXISTS items (
                        id TEXT PRIMARY KEY,
                        evidence_id TEXT NOT NULL REFERENCES evidence(id),
                        type TEXT NOT NULL,
                        title TEXT NOT NULL,
                        summary TEXT NOT NULL DEFAULT '',
                        payload_json TEXT NOT NULL,
                        status TEXT NOT NULL,
                        created_by TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS item_revisions (
                        id TEXT PRIMARY KEY,
                        item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
                        revision_number INTEGER NOT NULL,
                        title TEXT NOT NULL,
                        summary TEXT NOT NULL,
                        payload_json TEXT NOT NULL,
                        edited_by TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        UNIQUE(item_id, revision_number)
                    );

                    CREATE TABLE IF NOT EXISTS jobs (
                        id TEXT PRIMARY KEY,
                        source_url TEXT NOT NULL,
                        canonical_source_id TEXT,
                        target_type TEXT NOT NULL,
                        status TEXT NOT NULL,
                        stage TEXT NOT NULL,
                        item_id TEXT,
                        error_message TEXT,
                        idempotency_key TEXT,
                        created_by TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );

                    CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_user_idempotency
                        ON jobs(created_by, idempotency_key)
                        WHERE idempotency_key IS NOT NULL;

                    CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(
                        item_id UNINDEXED,
                        title,
                        summary,
                        search_text
                    );
                    """
                )
                self._migrate_evidence_table_if_needed(conn)
                self._rebuild_fts_if_needed(conn)

    def _rebuild_fts_if_needed(self, conn: sqlite3.Connection) -> None:
        version = int(conn.execute("PRAGMA user_version;").fetchone()[0])
        if version >= _SCHEMA_VERSION:
            return
        rows = conn.execute(
            "SELECT id, title, summary, payload_json FROM items"
        ).fetchall()
        conn.execute("DELETE FROM items_fts;")
        for row in rows:
            payload = RecipePayload.model_validate_json(row["payload_json"])
            search_text = build_search_text(payload)
            conn.execute(
                """
                INSERT INTO items_fts (item_id, title, summary, search_text)
                VALUES (?, ?, ?, ?)
                """,
                (
                    row["id"],
                    unicodedata.normalize("NFC", row["title"]),
                    unicodedata.normalize("NFC", row["summary"]),
                    unicodedata.normalize("NFC", search_text),
                ),
            )
        conn.execute(f"PRAGMA user_version = {_SCHEMA_VERSION};")

    def _migrate_evidence_table_if_needed(self, conn: sqlite3.Connection) -> None:
        columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(evidence)").fetchall()
        }
        if "extraction_mode" in columns:
            return

        if conn.in_transaction:
            conn.commit()

        conn.execute("PRAGMA foreign_keys=OFF;")
        conn.execute("PRAGMA legacy_alter_table=ON;")
        try:
            conn.execute("BEGIN;")
            conn.execute(
                """
                CREATE TABLE evidence_new (
                    id TEXT PRIMARY KEY,
                    canonical_source_id TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    extraction_mode TEXT NOT NULL DEFAULT 'real',
                    source_url TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    description TEXT NOT NULL DEFAULT '',
                    transcript TEXT NOT NULL DEFAULT '',
                    ocr_text TEXT NOT NULL DEFAULT '',
                    thumbnail_url TEXT,
                    created_at TEXT NOT NULL,
                    UNIQUE(canonical_source_id, extraction_mode)
                );
                """
            )
            conn.execute(
                """
                INSERT INTO evidence_new (
                    id, canonical_source_id, platform, extraction_mode,
                    source_url, title, description, transcript, ocr_text,
                    thumbnail_url, created_at
                )
                SELECT
                    id,
                    canonical_source_id,
                    platform,
                    CASE
                        WHEN thumbnail_url LIKE 'https://cdn.example.com/mock/%' THEN 'mock'
                        ELSE 'real'
                    END,
                    source_url,
                    title,
                    description,
                    transcript,
                    ocr_text,
                    thumbnail_url,
                    created_at
                FROM evidence;
                """
            )
            conn.execute("DROP TABLE evidence;")
            conn.execute("ALTER TABLE evidence_new RENAME TO evidence;")
            conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.execute("PRAGMA legacy_alter_table=OFF;")
            conn.execute("PRAGMA foreign_keys=ON;")

        fk_violations = conn.execute("PRAGMA foreign_key_check;").fetchall()
        if fk_violations:
            raise RuntimeError(f"Foreign key violations after evidence migration: {fk_violations}")

    def get_evidence_by_canonical_source_id(
        self,
        canonical_source_id: str,
        *,
        extraction_mode: str = "real",
    ) -> EvidenceRecord | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM evidence WHERE canonical_source_id = ? AND extraction_mode = ?",
                (canonical_source_id, extraction_mode),
            ).fetchone()
            return _row_to_evidence(row) if row else None

    def upsert_evidence(self, record: EvidenceRecord) -> EvidenceRecord:
        with self._lock, self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM evidence WHERE canonical_source_id = ? AND extraction_mode = ?",
                (record.canonical_source_id, record.extraction_mode),
            ).fetchone()
            if existing:
                return _row_to_evidence(existing)
            try:
                conn.execute(
                    """
                    INSERT INTO evidence (
                        id, canonical_source_id, platform, extraction_mode,
                        source_url, title, description, transcript, ocr_text,
                        thumbnail_url, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record.id,
                        record.canonical_source_id,
                        record.platform,
                        record.extraction_mode,
                        record.source_url,
                        record.title,
                        record.description,
                        record.transcript,
                        record.ocr_text,
                        record.thumbnail_url,
                        record.created_at,
                    ),
                )
                return record
            except sqlite3.IntegrityError:
                row = conn.execute(
                    "SELECT * FROM evidence WHERE canonical_source_id = ? AND extraction_mode = ?",
                    (record.canonical_source_id, record.extraction_mode),
                ).fetchone()
                if row:
                    return _row_to_evidence(row)
                raise

    def get_job(self, job_id: str) -> JobResponse | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return _row_to_job(row) if row else None

    def get_job_by_idempotency_key(
        self,
        created_by: str,
        idempotency_key: str,
    ) -> JobResponse | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE created_by = ? AND idempotency_key = ?",
                (created_by, idempotency_key),
            ).fetchone()
            return _row_to_job(row) if row else None

    def create_job(
        self,
        *,
        source_url: str,
        canonical_source_id: str | None,
        target_type: TargetType,
        created_by: str,
        idempotency_key: str | None = None,
        status: JobStatus = "queued",
        stage: JobStage = "queued",
    ) -> tuple[JobResponse, bool]:
        """Insert a job, returning `(job, created)` and deduplicating on idempotency key."""
        now = utc_now_iso()
        job_id = str(uuid.uuid4())
        with self._lock, self._connect() as conn:
            if idempotency_key is not None:
                existing = conn.execute(
                    "SELECT * FROM jobs WHERE created_by = ? AND idempotency_key = ?",
                    (created_by, idempotency_key),
                ).fetchone()
                if existing:
                    return _row_to_job(existing), False
            try:
                conn.execute(
                    """
                    INSERT INTO jobs (
                        id, source_url, canonical_source_id, target_type,
                        status, stage, item_id, error_message,
                        idempotency_key, created_by, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        job_id,
                        source_url,
                        canonical_source_id,
                        target_type,
                        status,
                        stage,
                        None,
                        None,
                        idempotency_key,
                        created_by,
                        now,
                        now,
                    ),
                )
            except sqlite3.IntegrityError:
                if idempotency_key is not None:
                    existing = conn.execute(
                        "SELECT * FROM jobs WHERE created_by = ? AND idempotency_key = ?",
                        (created_by, idempotency_key),
                    ).fetchone()
                    if existing:
                        return _row_to_job(existing), False
                raise
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return _row_to_job(row), True

    def update_job(
        self,
        job_id: str,
        *,
        canonical_source_id: Any = _UNSET,
        status: Any = _UNSET,
        stage: Any = _UNSET,
        item_id: Any = _UNSET,
        error_message: Any = _UNSET,
    ) -> JobResponse | None:
        fields: list[str] = ["updated_at = ?"]
        values: list[Any] = [utc_now_iso()]
        for column, value in (
            ("canonical_source_id", canonical_source_id),
            ("status", status),
            ("stage", stage),
            ("item_id", item_id),
            ("error_message", error_message),
        ):
            if value is not _UNSET:
                fields.append(f"{column} = ?")
                values.append(value)
        values.append(job_id)
        with self._lock, self._connect() as conn:
            conn.execute(
                f"UPDATE jobs SET {', '.join(fields)} WHERE id = ?",
                values,
            )
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return _row_to_job(row) if row else None

    def list_jobs(self, limit: int = 10) -> list[JobResponse]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM jobs
                ORDER BY
                    CASE status
                        WHEN 'running' THEN 0
                        WHEN 'queued' THEN 1
                        ELSE 2
                    END ASC,
                    created_at DESC,
                    rowid DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [_row_to_job(row) for row in rows]

    def list_incomplete_jobs(self) -> list[JobResponse]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM jobs
                WHERE status IN ('queued', 'running')
                ORDER BY created_at ASC, rowid ASC
                """
            ).fetchall()
            return [_row_to_job(row) for row in rows]

    def _insert_item_in_tx(
        self,
        conn: sqlite3.Connection,
        *,
        evidence_id: str,
        item_type: TargetType,
        payload: RecipePayload,
        status: ItemStatus,
        created_by: str,
        now: str,
    ) -> str:
        item_id = str(uuid.uuid4())
        revision_id = str(uuid.uuid4())
        payload_json = payload.model_dump_json()
        search_text = build_search_text(payload)
        conn.execute(
            """
            INSERT INTO items (
                id, evidence_id, type, title, summary,
                payload_json, status, created_by, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item_id,
                evidence_id,
                item_type,
                payload.title,
                payload.summary,
                payload_json,
                status,
                created_by,
                now,
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO item_revisions (
                id, item_id, revision_number, title, summary,
                payload_json, edited_by, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                revision_id,
                item_id,
                1,
                payload.title,
                payload.summary,
                payload_json,
                created_by,
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO items_fts (item_id, title, summary, search_text)
            VALUES (?, ?, ?, ?)
            """,
            (
                item_id,
                unicodedata.normalize("NFC", payload.title),
                unicodedata.normalize("NFC", payload.summary),
                unicodedata.normalize("NFC", search_text),
            ),
        )
        return item_id

    def create_item(
        self,
        *,
        evidence_id: str,
        item_type: TargetType,
        payload: RecipePayload,
        status: ItemStatus,
        created_by: str,
    ) -> ItemDetail:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            item_id = self._insert_item_in_tx(
                conn,
                evidence_id=evidence_id,
                item_type=item_type,
                payload=payload,
                status=status,
                created_by=created_by,
                now=now,
            )
            row = conn.execute(
                """
                SELECT i.*, e.source_url, e.thumbnail_url
                FROM items i
                JOIN evidence e ON e.id = i.evidence_id
                WHERE i.id = ?
                """,
                (item_id,),
            ).fetchone()
            return _row_to_item_detail(row)

    def complete_job_with_item(
        self,
        *,
        job_id: str,
        evidence_id: str,
        item_type: TargetType,
        payload: RecipePayload,
        status: ItemStatus,
        created_by: str,
    ) -> ItemDetail:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            item_id = self._insert_item_in_tx(
                conn,
                evidence_id=evidence_id,
                item_type=item_type,
                payload=payload,
                status=status,
                created_by=created_by,
                now=now,
            )
            cursor = conn.execute(
                """
                UPDATE jobs
                SET status = 'succeeded', stage = 'done', item_id = ?,
                    error_message = NULL, updated_at = ?
                WHERE id = ?
                """,
                (item_id, now, job_id),
            )
            if cursor.rowcount != 1:
                raise LookupError(f"Job '{job_id}' not found")
            row = conn.execute(
                """
                SELECT i.*, e.source_url, e.thumbnail_url
                FROM items i
                JOIN evidence e ON e.id = i.evidence_id
                WHERE i.id = ?
                """,
                (item_id,),
            ).fetchone()
            return _row_to_item_detail(row)

    def get_item(self, item_id: str) -> ItemDetail | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT i.*, e.source_url, e.thumbnail_url
                FROM items i
                JOIN evidence e ON e.id = i.evidence_id
                WHERE i.id = ?
                """,
                (item_id,),
            ).fetchone()
            return _row_to_item_detail(row) if row else None

    def list_items(
        self,
        *,
        item_type: TargetType | None = None,
        q: str | None = None,
        created_by: str | None = None,
    ) -> list[ItemSummary]:
        clauses: list[str] = []
        params: list[Any] = []

        if item_type is not None:
            clauses.append("i.type = ?")
            params.append(item_type)
        if created_by is not None:
            clauses.append("i.created_by = ?")
            params.append(created_by)
        if q is not None and q.strip():
            fts_query = build_fts_query(q)
            if fts_query is None:
                return []
            clauses.append("i.id IN (SELECT item_id FROM items_fts WHERE items_fts MATCH ?)")
            params.append(fts_query)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT i.*, e.source_url, e.thumbnail_url
            FROM items i
            JOIN evidence e ON e.id = i.evidence_id
            {where_sql}
            ORDER BY i.created_at DESC, i.rowid DESC
        """
        with self._lock, self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [_row_to_item_summary(row) for row in rows]

    def update_item(
        self,
        *,
        item_id: str,
        payload: RecipePayload,
        status: ItemStatus,
        edited_by: str,
    ) -> ItemDetail | None:
        now = utc_now_iso()
        revision_id = str(uuid.uuid4())
        payload_json = payload.model_dump_json()
        search_text = build_search_text(payload)
        with self._lock, self._connect() as conn:
            exists = conn.execute("SELECT 1 FROM items WHERE id = ?", (item_id,)).fetchone()
            if not exists:
                return None

            next_rev_row = conn.execute(
                "SELECT COALESCE(MAX(revision_number), 0) + 1 AS next_rev FROM item_revisions WHERE item_id = ?",
                (item_id,),
            ).fetchone()
            next_revision = int(next_rev_row["next_rev"])

            conn.execute(
                """
                UPDATE items
                SET title = ?, summary = ?, payload_json = ?, status = ?, updated_at = ?
                WHERE id = ?
                """,
                (payload.title, payload.summary, payload_json, status, now, item_id),
            )
            conn.execute(
                """
                INSERT INTO item_revisions (
                    id, item_id, revision_number, title, summary,
                    payload_json, edited_by, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    revision_id,
                    item_id,
                    next_revision,
                    payload.title,
                    payload.summary,
                    payload_json,
                    edited_by,
                    now,
                ),
            )
            conn.execute("DELETE FROM items_fts WHERE item_id = ?", (item_id,))
            conn.execute(
                """
                INSERT INTO items_fts (item_id, title, summary, search_text)
                VALUES (?, ?, ?, ?)
                """,
                (
                    item_id,
                    unicodedata.normalize("NFC", payload.title),
                    unicodedata.normalize("NFC", payload.summary),
                    unicodedata.normalize("NFC", search_text),
                ),
            )
            row = conn.execute(
                """
                SELECT i.*, e.source_url, e.thumbnail_url
                FROM items i
                JOIN evidence e ON e.id = i.evidence_id
                WHERE i.id = ?
                """,
                (item_id,),
            ).fetchone()
            return _row_to_item_detail(row)

    def delete_item(self, item_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cursor = conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
            if cursor.rowcount == 0:
                return False
            conn.execute("DELETE FROM items_fts WHERE item_id = ?", (item_id,))
            return True

    def list_item_revisions(self, item_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, item_id, revision_number, title, summary,
                       payload_json, edited_by, created_at
                FROM item_revisions
                WHERE item_id = ?
                ORDER BY revision_number ASC
                """,
                (item_id,),
            ).fetchall()
            return [dict(row) for row in rows]
