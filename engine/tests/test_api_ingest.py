"""Boundary tests for auth, URL canonicalization, ingestion lifecycle, caching, recovery, and static SPA mount."""

import asyncio
import sqlite3
from pathlib import Path

import httpx
import pytest

from engine.adapters.base import CanonicalSource, StageCallback, canonicalize_instagram_reel_url
from engine.adapters.mock import MockInstagramAdapter
from engine.adapters.router import AdapterRouter
from engine.db import Database
from engine.main import create_app
from engine.models import EvidenceRecord, Ingredient, JobStage, RecipePayload, RecipeStep
from conftest import GF_HEADERS, NICO_HEADERS, make_settings, poll_job


class CountingMockInstagramAdapter:
    platform = "instagram_reel"

    def __init__(self, *, extraction_mode: str = "mock") -> None:
        self.extraction_mode = extraction_mode
        self._inner = MockInstagramAdapter()
        self.extract_calls = 0

    def canonicalize(self, url: str) -> CanonicalSource | None:
        return self._inner.canonicalize(url)

    async def extract_evidence(
        self,
        source: CanonicalSource,
        on_stage: StageCallback,
    ) -> EvidenceRecord:
        self.extract_calls += 1
        record = await self._inner.extract_evidence(source, on_stage)
        return record.model_copy(update={"extraction_mode": self.extraction_mode})


async def test_health_is_public(client: httpx.AsyncClient) -> None:
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/v1/me"),
        ("POST", "/v1/ingest"),
        ("GET", "/v1/jobs"),
        ("GET", "/v1/jobs/missing"),
        ("GET", "/v1/items"),
        ("GET", "/v1/items/missing"),
        ("PATCH", "/v1/items/missing"),
        ("DELETE", "/v1/items/missing"),
    ],
)
async def test_protected_routes_reject_missing_or_invalid_api_key(
    client: httpx.AsyncClient,
    method: str,
    path: str,
) -> None:
    missing = await client.request(method, path)
    assert missing.status_code == 401

    invalid = await client.request(method, path, headers={"X-API-Key": "wrong-key"})
    assert invalid.status_code == 401


async def test_me_returns_authenticated_username(client: httpx.AsyncClient) -> None:
    nico = await client.get("/v1/me", headers=NICO_HEADERS)
    assert nico.status_code == 200
    assert nico.json() == {"user": "nico"}

    gf = await client.get("/v1/me", headers=GF_HEADERS)
    assert gf.status_code == 200
    assert gf.json() == {"user": "gf"}


@pytest.mark.parametrize(
    ("raw_url", "expected_id", "expected_url"),
    [
        (
            "https://instagram.com/reel/AbC123_-x/?igsh=foo#bar",
            "ig_reel:AbC123_-x",
            "https://www.instagram.com/reel/AbC123_-x/",
        ),
        (
            "https://www.instagram.com/reels/XYZ789/",
            "ig_reel:XYZ789",
            "https://www.instagram.com/reel/XYZ789/",
        ),
        (
            "http://m.instagram.com/reel/Mob123?utm_source=ig_web_copy_link",
            "ig_reel:Mob123",
            "https://www.instagram.com/reel/Mob123/",
        ),
        (
            "https://www.instagram.com/chef.nico/reel/UserReel1/",
            "ig_reel:UserReel1",
            "https://www.instagram.com/reel/UserReel1/",
        ),
        (
            "https://instagram.com/chef_nico/reels/UserReels2?foo=bar",
            "ig_reel:UserReels2",
            "https://www.instagram.com/reel/UserReels2/",
        ),
    ],
)
def test_canonicalize_supported_instagram_reel_urls(
    raw_url: str,
    expected_id: str,
    expected_url: str,
) -> None:
    result = canonicalize_instagram_reel_url(raw_url)
    assert result is not None
    assert result.canonical_source_id == expected_id
    assert result.canonical_url == expected_url
    assert result.platform == "instagram_reel"


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "not-a-url",
        "ftp://www.instagram.com/reel/AbC123/",
        "https://www.tiktok.com/@chef/video/123456",
        "https://www.youtube.com/shorts/AbC123",
        "https://www.instagram.com/p/AbC123/",
        "https://www.instagram.com/tv/AbC123/",
        "https://www.instagram.com/stories/chef/123456/",
        "https://www.instagram.com/reel/AbC123/extra/",
        "https://www.instagram.com/reel/reel/AbC123/",
        "https://www.instagram.com/chef/",
    ],
)
def test_canonicalize_rejects_unsupported_urls(bad_url: str) -> None:
    assert canonicalize_instagram_reel_url(bad_url) is None


async def test_ingest_rejects_unsupported_url_with_422(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/v1/ingest",
        json={"url": "https://www.tiktok.com/@user/video/999"},
        headers=NICO_HEADERS,
    )
    assert response.status_code == 422


async def test_full_ingest_lifecycle_and_stage_transitions(tmp_path: Path) -> None:
    recorded_stages: list[tuple[str, JobStage]] = []
    app = create_app(make_settings(tmp_path))
    app.state.worker._on_stage_transition = lambda job_id, stage: recorded_stages.append(
        (job_id, stage)
    )

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            submit = await client.post(
                "/v1/ingest",
                json={"url": "https://www.instagram.com/reel/GoodPasta1/?igsh=abc"},
                headers=NICO_HEADERS,
            )
            assert submit.status_code == 202
            submit_body = submit.json()
            job_id = submit_body["job_id"]
            assert submit_body["status"] == "queued"
            assert submit_body["stage"] == "queued"

            job = await poll_job(client, job_id)
            assert job["status"] == "succeeded"
            assert job["stage"] == "done"
            assert job["canonical_source_id"] == "ig_reel:GoodPasta1"
            assert job["source_url"] == "https://www.instagram.com/reel/GoodPasta1/"
            assert job["created_by"] == "nico"
            assert job["item_id"] is not None

            stages_for_job = [stage for jid, stage in recorded_stages if jid == job_id]
            assert stages_for_job == [
                "fetching_media",
                "transcribing",
                "reading_frames",
                "extracting",
                "done",
            ]

            jobs_list = await client.get("/v1/jobs?limit=10", headers=NICO_HEADERS)
            assert jobs_list.status_code == 200
            assert len(jobs_list.json()["jobs"]) == 1

            missing_job = await client.get("/v1/jobs/does-not-exist", headers=NICO_HEADERS)
            assert missing_job.status_code == 404

            item_resp = await client.get(f"/v1/items/{job['item_id']}", headers=NICO_HEADERS)
            assert item_resp.status_code == 200
            item = item_resp.json()
            assert item["status"] == "ready"
            assert item["title"] == "Crispy Garlic Butter Pasta"
            assert item["source_url"] == "https://www.instagram.com/reel/GoodPasta1/"
            assert item["thumbnail_url"] is not None
            assert item["created_by"] == "nico"
            assert any(step["time_seconds"] for step in item["payload"]["steps"])


async def test_idempotency_key_body_header_and_user_scope(client: httpx.AsyncClient) -> None:
    first = await client.post(
        "/v1/ingest",
        json={
            "url": "https://www.instagram.com/reel/IdemBody1/",
            "idempotency_key": "same-key",
        },
        headers=NICO_HEADERS,
    )
    assert first.status_code == 202
    first_id = first.json()["job_id"]

    duplicate_body = await client.post(
        "/v1/ingest",
        json={
            "url": "https://www.instagram.com/reel/IdemBody1/",
            "idempotency_key": "same-key",
        },
        headers=NICO_HEADERS,
    )
    assert duplicate_body.status_code == 202
    assert duplicate_body.json()["job_id"] == first_id

    duplicate_header = await client.post(
        "/v1/ingest",
        json={"url": "https://www.instagram.com/reel/IdemBody1/"},
        headers={**NICO_HEADERS, "Idempotency-Key": "same-key"},
    )
    assert duplicate_header.status_code == 202
    assert duplicate_header.json()["job_id"] == first_id

    other_user = await client.post(
        "/v1/ingest",
        json={"url": "https://www.instagram.com/reel/IdemBody1/"},
        headers={**GF_HEADERS, "Idempotency-Key": "same-key"},
    )
    assert other_user.status_code == 202
    other_id = other_user.json()["job_id"]
    assert other_id != first_id

    await poll_job(client, first_id, headers=NICO_HEADERS)
    await poll_job(client, other_id, headers=GF_HEADERS)


async def test_duplicate_reel_reuses_cached_evidence(tmp_path: Path) -> None:
    counting_adapter = CountingMockInstagramAdapter()
    recorded_stages: list[tuple[str, JobStage]] = []
    app = create_app(
        make_settings(tmp_path),
        adapter_router=AdapterRouter([counting_adapter]),
    )
    app.state.worker._on_stage_transition = lambda job_id, stage: recorded_stages.append(
        (job_id, stage)
    )

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            first_submit = await client.post(
                "/v1/ingest",
                json={"url": "https://www.instagram.com/reel/SharedPasta99/"},
                headers=NICO_HEADERS,
            )
            first_job = await poll_job(client, first_submit.json()["job_id"], headers=NICO_HEADERS)
            assert first_job["status"] == "succeeded"
            assert counting_adapter.extract_calls == 1

            second_submit = await client.post(
                "/v1/ingest",
                json={"url": "https://m.instagram.com/reels/SharedPasta99/?igsh=dup"},
                headers=GF_HEADERS,
            )
            second_job_id = second_submit.json()["job_id"]
            second_job = await poll_job(client, second_job_id, headers=GF_HEADERS)
            assert second_job["status"] == "succeeded"
            assert counting_adapter.extract_calls == 1
            assert second_job["item_id"] != first_job["item_id"]

            second_stages = [stage for jid, stage in recorded_stages if jid == second_job_id]
            assert second_stages == ["extracting", "done"]

            items = await client.get("/v1/items", headers=NICO_HEADERS)
            assert len(items.json()["items"]) == 2


async def test_unusable_reel_fails_without_creating_item(client: httpx.AsyncClient) -> None:
    submit = await client.post(
        "/v1/ingest",
        json={"url": "https://www.instagram.com/reel/cat_unusable_01/"},
        headers=NICO_HEADERS,
    )
    assert submit.status_code == 202
    job = await poll_job(client, submit.json()["job_id"])
    assert job["status"] == "failed"
    assert job["stage"] == "failed"
    assert job["item_id"] is None
    assert job["error_message"]

    items = await client.get("/v1/items", headers=NICO_HEADERS)
    assert items.json()["items"] == []


async def test_media_fetch_error_fails_cleanly_without_crashing_worker(
    client: httpx.AsyncClient,
) -> None:
    bad_submit = await client.post(
        "/v1/ingest",
        json={"url": "https://www.instagram.com/reel/private_error_01/"},
        headers=NICO_HEADERS,
    )
    bad_job = await poll_job(client, bad_submit.json()["job_id"])
    assert bad_job["status"] == "failed"
    assert bad_job["stage"] == "failed"
    assert bad_job["item_id"] is None
    assert "private" in (bad_job["error_message"] or "").lower()

    good_submit = await client.post(
        "/v1/ingest",
        json={"url": "https://www.instagram.com/reel/AfterFailureGood/"},
        headers=NICO_HEADERS,
    )
    good_job = await poll_job(client, good_submit.json()["job_id"])
    assert good_job["status"] == "succeeded"
    assert good_job["item_id"] is not None


async def test_incomplete_reel_saves_as_needs_review(client: httpx.AsyncClient) -> None:
    submit = await client.post(
        "/v1/ingest",
        json={"url": "https://www.instagram.com/reel/noodles_review_01/"},
        headers=NICO_HEADERS,
    )
    job = await poll_job(client, submit.json()["job_id"])
    assert job["status"] == "succeeded"
    assert job["item_id"] is not None

    item_resp = await client.get(f"/v1/items/{job['item_id']}", headers=NICO_HEADERS)
    assert item_resp.status_code == 200
    item = item_resp.json()
    assert item["status"] == "needs_review"
    assert len(item["payload"]["missing_information"]) >= 1
    assert item["payload"]["confidence"] == "low"


async def test_worker_recovers_queued_and_running_jobs_on_startup(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    db = Database(settings.db_path)
    db.init_db()
    queued_job, _ = db.create_job(
        source_url="https://www.instagram.com/reel/RecoverQueued1/",
        canonical_source_id="ig_reel:RecoverQueued1",
        target_type="recipe",
        created_by="nico",
        status="queued",
        stage="queued",
    )
    running_job, _ = db.create_job(
        source_url="https://www.instagram.com/reel/RecoverRunning2/",
        canonical_source_id="ig_reel:RecoverRunning2",
        target_type="recipe",
        created_by="gf",
        status="running",
        stage="transcribing",
    )

    app = create_app(settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            recovered_q = await poll_job(client, queued_job.id, headers=NICO_HEADERS)
            recovered_r = await poll_job(client, running_job.id, headers=GF_HEADERS)
            assert recovered_q["status"] == "succeeded"
            assert recovered_r["status"] == "succeeded"


async def test_static_spa_fallback_does_not_shadow_api_routes(tmp_path: Path) -> None:
    static_dir = tmp_path / "web_dist"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html><body>Mini Chef SPA</body></html>", encoding="utf-8")
    (static_dir / "asset.txt").write_text("static-ok", encoding="utf-8")
    secret_file = tmp_path / "secret.txt"
    secret_file.write_text("do-not-expose", encoding="utf-8")

    settings = make_settings(tmp_path / "data", static_dir=str(static_dir))
    app = create_app(settings)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            assert (await client.get("/health")).json() == {"status": "ok"}
            assert (await client.get("/v1/me", headers=NICO_HEADERS)).json() == {"user": "nico"}
            assert (await client.get("/v1/nonexistent")).status_code == 404
            assert (await client.get("/asset.txt")).text == "static-ok"
            assert "Mini Chef SPA" in (await client.get("/recipes/some-id")).text
            traversal = await client.get("/..%2Fsecret.txt")
            assert "do-not-expose" not in traversal.text


async def test_startup_fails_without_configured_api_keys(tmp_path: Path) -> None:
    app = create_app(make_settings(tmp_path, api_keys=""))
    with pytest.raises(RuntimeError, match="API_KEYS"):
        async with app.router.lifespan_context(app):
            pass

    non_ascii_settings = make_settings(tmp_path, api_keys="nico:caf\u00e9")
    with pytest.raises(ValueError, match="ASCII"):
        _ = non_ascii_settings.api_keys_map


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://[invalid/reel/AbC123/",
        "https://instagram.com:999999/reel/AbC123/",
    ],
)
async def test_malformed_url_authorities_return_422_not_500(
    client: httpx.AsyncClient,
    bad_url: str,
) -> None:
    assert canonicalize_instagram_reel_url(bad_url) is None
    response = await client.post(
        "/v1/ingest",
        json={"url": bad_url},
        headers=NICO_HEADERS,
    )
    assert response.status_code == 422


async def test_non_ascii_api_key_header_returns_401_not_500(client: httpx.AsyncClient) -> None:
    response = await client.get("/v1/me", headers=[(b"x-api-key", b"caf\xe9-key")])
    assert response.status_code == 401


def test_complete_job_with_item_rolls_back_atomically_on_missing_job(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    db = Database(settings.db_path)
    db.init_db()
    evidence = db.upsert_evidence(
        EvidenceRecord(
            id="ev-atomic-1",
            canonical_source_id="ig_reel:Atomic1",
            platform="instagram_reel",
            extraction_mode="mock",
            source_url="https://www.instagram.com/reel/Atomic1/",
            created_at="2026-01-01T00:00:00.000000Z",
        )
    )
    payload = RecipePayload(
        title="Atomic Rollback Pasta",
        summary="Should never persist if job update fails.",
        ingredients=[Ingredient(item="garlic")],
        steps=[RecipeStep(step_number=1, instruction="Cook garlic.")],
        confidence="high",
    )
    with pytest.raises(LookupError, match="missing-job"):
        db.complete_job_with_item(
            job_id="missing-job",
            evidence_id=evidence.id,
            item_type="recipe",
            payload=payload,
            status="ready",
            created_by="nico",
        )
    assert db.list_items() == []
    assert db.list_items(q="garlic") == []


def test_app_lifespan_restart_across_new_event_loop_processes_jobs(tmp_path: Path) -> None:
    app = create_app(make_settings(tmp_path))

    async def ingest_once(shortcode: str) -> str:
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                submit = await client.post(
                    "/v1/ingest",
                    json={"url": f"https://www.instagram.com/reel/{shortcode}/"},
                    headers=NICO_HEADERS,
                )
                assert submit.status_code == 202
                job = await poll_job(client, submit.json()["job_id"])
                assert job["status"] == "succeeded"
                assert job["item_id"] is not None
                return job["item_id"]

    first_item = asyncio.run(ingest_once("LoopOne1"))
    second_item = asyncio.run(ingest_once("LoopTwo2"))
    assert first_item != second_item


async def test_evidence_cache_is_partitioned_by_extraction_mode(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    mock_adapter = CountingMockInstagramAdapter(extraction_mode="mock")
    real_adapter = CountingMockInstagramAdapter(extraction_mode="real")

    mock_app = create_app(settings, adapter_router=AdapterRouter([mock_adapter]))
    async with mock_app.router.lifespan_context(mock_app):
        transport = httpx.ASGITransport(app=mock_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r1 = await client.post(
                "/v1/ingest",
                json={"url": "https://www.instagram.com/reel/ModeCache1/"},
                headers=NICO_HEADERS,
            )
            assert (await poll_job(client, r1.json()["job_id"]))["status"] == "succeeded"
    assert mock_adapter.extract_calls == 1

    real_app = create_app(settings, adapter_router=AdapterRouter([real_adapter]))
    async with real_app.router.lifespan_context(real_app):
        transport = httpx.ASGITransport(app=real_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r2 = await client.post(
                "/v1/ingest",
                json={"url": "https://www.instagram.com/reel/ModeCache1/"},
                headers=NICO_HEADERS,
            )
            assert (await poll_job(client, r2.json()["job_id"]))["status"] == "succeeded"
            assert real_adapter.extract_calls == 1

            r3 = await client.post(
                "/v1/ingest",
                json={"url": "https://www.instagram.com/reel/ModeCache1/"},
                headers=GF_HEADERS,
            )
            assert (await poll_job(client, r3.json()["job_id"], headers=GF_HEADERS))["status"] == "succeeded"
            assert real_adapter.extract_calls == 1


def test_init_db_migrates_legacy_evidence_table_preserving_ids(tmp_path: Path) -> None:
    db_path = tmp_path / "engine.db"
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE evidence (
                id TEXT PRIMARY KEY,
                canonical_source_id TEXT UNIQUE NOT NULL,
                platform TEXT NOT NULL,
                source_url TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '',
                transcript TEXT NOT NULL DEFAULT '',
                ocr_text TEXT NOT NULL DEFAULT '',
                thumbnail_url TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE items (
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
            INSERT INTO evidence VALUES (
                'ev-legacy-1',
                'ig_reel:Legacy1',
                'instagram_reel',
                'https://www.instagram.com/reel/Legacy1/',
                'Legacy Pasta',
                '',
                '',
                '',
                'https://cdn.example.com/mock/Legacy1.jpg',
                '2026-01-01T00:00:00.000000Z'
            );
            INSERT INTO items VALUES (
                'item-legacy-1',
                'ev-legacy-1',
                'recipe',
                'Legacy Pasta',
                '',
                '{"title":"Legacy Pasta","summary":"","ingredients":[{"item":"pasta"}],"steps":[{"step_number":1,"instruction":"Boil."}],"tools":[],"tags":[],"missing_information":[],"confidence":"high"}',
                'ready',
                'nico',
                '2026-01-01T00:00:00.000000Z',
                '2026-01-01T00:00:00.000000Z'
            );
            """
        )
        conn.commit()
    finally:
        conn.close()

    db = Database(db_path)
    db.init_db()

    check_conn = sqlite3.connect(db_path)
    try:
        assert check_conn.execute("PRAGMA foreign_key_check;").fetchall() == []
    finally:
        check_conn.close()

    migrated_mock = db.get_evidence_by_canonical_source_id(
        "ig_reel:Legacy1",
        extraction_mode="mock",
    )
    assert migrated_mock is not None
    assert migrated_mock.id == "ev-legacy-1"

    item = db.get_item("item-legacy-1")
    assert item is not None
    assert item.title == "Legacy Pasta"

    real_ev = db.upsert_evidence(
        EvidenceRecord(
            id="ev-legacy-real-1",
            canonical_source_id="ig_reel:Legacy1",
            platform="instagram_reel",
            extraction_mode="real",
            source_url="https://www.instagram.com/reel/Legacy1/",
            created_at="2026-01-02T00:00:00.000000Z",
        )
    )
    assert real_ev.id == "ev-legacy-real-1"
    assert db.get_evidence_by_canonical_source_id("ig_reel:Legacy1", extraction_mode="mock") is not None
    assert db.get_evidence_by_canonical_source_id("ig_reel:Legacy1", extraction_mode="real") is not None


async def test_idempotency_key_conflict_for_different_reel_returns_409(
    client: httpx.AsyncClient,
) -> None:
    first = await client.post(
        "/v1/ingest",
        json={"url": "https://www.instagram.com/reel/FirstReel1/"},
        headers={**NICO_HEADERS, "Idempotency-Key": "k1"},
    )
    assert first.status_code == 202
    first_job_id = first.json()["job_id"]

    same_canonical = await client.post(
        "/v1/ingest",
        json={"url": "https://www.instagram.com/reel/FirstReel1/?igsh=dup"},
        headers={**NICO_HEADERS, "Idempotency-Key": "k1"},
    )
    assert same_canonical.status_code == 202
    assert same_canonical.json()["job_id"] == first_job_id

    conflict = await client.post(
        "/v1/ingest",
        json={"url": "https://www.instagram.com/reel/SecondReel2/"},
        headers={**NICO_HEADERS, "Idempotency-Key": "k1"},
    )
    assert conflict.status_code == 409

    await poll_job(client, first_job_id, headers=NICO_HEADERS)


def test_list_jobs_surfaces_running_job_with_more_than_ten_active_imports(tmp_path: Path) -> None:
    db = Database(make_settings(tmp_path).db_path)
    db.init_db()

    running_job, _ = db.create_job(
        source_url="https://www.instagram.com/reel/RunningOldest/",
        canonical_source_id="ig_reel:RunningOldest",
        target_type="recipe",
        created_by="nico",
        status="running",
        stage="transcribing",
    )
    for i in range(10):
        db.create_job(
            source_url=f"https://www.instagram.com/reel/Queued{i}/",
            canonical_source_id=f"ig_reel:Queued{i}",
            target_type="recipe",
            created_by="gf",
            status="queued",
            stage="queued",
        )
    db.create_job(
        source_url="https://www.instagram.com/reel/SucceededNewest/",
        canonical_source_id="ig_reel:SucceededNewest",
        target_type="recipe",
        created_by="nico",
        status="succeeded",
        stage="done",
    )

    jobs = db.list_jobs(limit=10)
    assert len(jobs) == 10
    assert jobs[0].id == running_job.id
    assert jobs[0].status == "running"
    assert all(job.status in {"running", "queued"} for job in jobs)


async def test_second_engine_instance_cannot_steal_active_worker_lock(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    app1 = create_app(settings)
    app2 = create_app(settings)

    async with app1.router.lifespan_context(app1):
        running_job, _ = app1.state.db.create_job(
            source_url="https://www.instagram.com/reel/ActiveLock1/",
            canonical_source_id="ig_reel:ActiveLock1",
            target_type="recipe",
            created_by="nico",
            status="running",
            stage="transcribing",
        )
        with pytest.raises(RuntimeError, match="already owns this database"):
            async with app2.router.lifespan_context(app2):
                pass

        still_running = app1.state.db.get_job(running_job.id)
        assert still_running is not None
        assert still_running.status == "running"
        assert still_running.stage == "transcribing"

    # Once app1 stops, app2 acquires the lock cleanly and recovers the job.
    async with app2.router.lifespan_context(app2):
        transport = httpx.ASGITransport(app=app2)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            recovered = await poll_job(client, running_job.id, headers=NICO_HEADERS)
            assert recovered["status"] == "succeeded"


async def test_second_engine_instance_does_not_run_init_db_before_worker_lock(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path)
    app1 = create_app(settings)
    app2 = create_app(settings)

    async with app1.router.lifespan_context(app1):
        conn = sqlite3.connect(settings.db_path)
        try:
            conn.execute("PRAGMA user_version = 0;")
            conn.commit()
        finally:
            conn.close()

        with pytest.raises(RuntimeError, match="already owns this database"):
            async with app2.router.lifespan_context(app2):
                pass

        check_conn = sqlite3.connect(settings.db_path)
        try:
            assert check_conn.execute("PRAGMA user_version;").fetchone()[0] == 0
        finally:
            check_conn.close()

    async with app2.router.lifespan_context(app2):
        final_conn = sqlite3.connect(settings.db_path)
        try:
            assert final_conn.execute("PRAGMA user_version;").fetchone()[0] == 2
        finally:
            final_conn.close()
