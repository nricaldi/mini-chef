"""Boundary tests for auth, URL canonicalization, ingestion lifecycle, caching, recovery, and static SPA mount."""

from pathlib import Path

import httpx
import pytest

from engine.adapters.base import CanonicalSource, StageCallback, canonicalize_instagram_reel_url
from engine.adapters.mock import MockInstagramAdapter
from engine.adapters.router import AdapterRouter
from engine.db import Database
from engine.main import create_app
from engine.models import EvidenceRecord, JobStage
from conftest import GF_HEADERS, NICO_HEADERS, make_settings, poll_job


class CountingMockInstagramAdapter:
    platform = "instagram_reel"

    def __init__(self) -> None:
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
        return await self._inner.extract_evidence(source, on_stage)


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
