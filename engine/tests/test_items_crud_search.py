"""Integration tests for item listing, recency ordering, FTS5 search, revisioned PATCH, and DELETE."""

import sqlite3
import unicodedata
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from engine.db import Database
from engine.models import EvidenceRecord, Ingredient, RecipePayload, RecipeStep
from conftest import GF_HEADERS, NICO_HEADERS, poll_job


def _seed_item(
    db: Database,
    *,
    canonical_source_id: str,
    title: str,
    summary: str,
    ingredients: list[Ingredient],
    steps: list[RecipeStep],
    tools: list[str],
    tags: list[str],
    created_by: str,
    status: str = "ready",
    missing_information: list[str] | None = None,
    confidence: str = "high",
) -> str:
    evidence = db.upsert_evidence(
        EvidenceRecord(
            id=f"ev-{canonical_source_id}",
            canonical_source_id=canonical_source_id,
            platform="instagram_reel",
            source_url=f"https://www.instagram.com/reel/{canonical_source_id.split(':')[-1]}/",
            thumbnail_url=f"https://cdn.example.com/{canonical_source_id.split(':')[-1]}.jpg",
            created_at="2026-01-01T00:00:00.000000Z",
        )
    )
    payload = RecipePayload(
        title=title,
        summary=summary,
        ingredients=ingredients,
        steps=steps,
        tools=tools,
        tags=tags,
        missing_information=missing_information or [],
        confidence=confidence,  # type: ignore[arg-type]
    )
    item = db.create_item(
        evidence_id=evidence.id,
        item_type="recipe",
        payload=payload,
        status=status,  # type: ignore[arg-type]
        created_by=created_by,
    )
    return item.id


async def test_recency_ordering_empty_params_and_created_by_filter(
    engine_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    db: Database = engine_app.state.db
    first_id = _seed_item(
        db,
        canonical_source_id="ig_reel:RecencyOne",
        title="First Recipe",
        summary="Older",
        ingredients=[Ingredient(item="flour")],
        steps=[RecipeStep(step_number=1, instruction="Mix.")],
        tools=["bowl"],
        tags=["baking"],
        created_by="nico",
    )
    second_id = _seed_item(
        db,
        canonical_source_id="ig_reel:RecencyTwo",
        title="Second Recipe",
        summary="Middle",
        ingredients=[Ingredient(item="oats")],
        steps=[RecipeStep(step_number=1, instruction="Soak.")],
        tools=["jar"],
        tags=["breakfast"],
        created_by="gf",
    )
    third_id = _seed_item(
        db,
        canonical_source_id="ig_reel:RecencyThree",
        title="Third Recipe",
        summary="Newest",
        ingredients=[Ingredient(item="garlic", preparation="finely minced")],
        steps=[RecipeStep(step_number=1, instruction="Saute.")],
        tools=["cast-iron skillet"],
        tags=["weeknight"],
        created_by="nico",
    )

    all_resp = await client.get("/v1/items?type=recipe&q=&created_by=", headers=NICO_HEADERS)
    assert all_resp.status_code == 200
    assert [item["id"] for item in all_resp.json()["items"]] == [
        third_id,
        second_id,
        first_id,
    ]

    nico_only = await client.get("/v1/items?created_by=nico", headers=NICO_HEADERS)
    assert nico_only.status_code == 200
    assert [item["id"] for item in nico_only.json()["items"]] == [third_id, first_id]

    gf_only = await client.get("/v1/items?created_by=gf", headers=GF_HEADERS)
    assert gf_only.status_code == 200
    assert [item["id"] for item in gf_only.json()["items"]] == [second_id]


@pytest.mark.parametrize(
    ("query", "expected_present"),
    [
        ("Crispy", True),
        ("garlic", True),
        ("garl", True),
        ("minced", True),
        ("skillet", True),
        ("weeknight", True),
        ("garlic skillet", True),
        ('"pasta"', True),
        ("garlic AND butter", True),
        ("OR NOT * ^ :", False),
        ("???!!!", False),
        ("((()))", False),
    ],
)
async def test_fts5_search_fields_prefix_and_punctuation_safety(
    client: httpx.AsyncClient,
    query: str,
    expected_present: bool,
) -> None:
    submit = await client.post(
        "/v1/ingest",
        json={"url": "https://www.instagram.com/reel/SearchPasta1/"},
        headers=NICO_HEADERS,
    )
    job = await poll_job(client, submit.json()["job_id"])
    assert job["status"] == "succeeded"

    resp = await client.get("/v1/items", params={"type": "recipe", "q": query}, headers=NICO_HEADERS)
    assert resp.status_code == 200
    items = resp.json()["items"]
    if expected_present:
        assert len(items) == 1
        assert items[0]["id"] == job["item_id"]
    else:
        assert items == []


async def test_get_patch_revisions_fts_sync_and_delete(
    engine_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    submit = await client.post(
        "/v1/ingest",
        json={"url": "https://www.instagram.com/reel/Edit_review_01/"},
        headers=NICO_HEADERS,
    )
    job = await poll_job(client, submit.json()["job_id"])
    item_id = job["item_id"]
    assert item_id is not None

    detail_resp = await client.get(f"/v1/items/{item_id}", headers=NICO_HEADERS)
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["status"] == "needs_review"
    assert detail["source_url"] == "https://www.instagram.com/reel/Edit_review_01/"
    assert detail["thumbnail_url"] == "https://cdn.example.com/mock/Edit_review_01.jpg"
    original_missing = list(detail["payload"]["missing_information"])
    assert len(original_missing) >= 1

    updated_payload = dict(detail["payload"])
    updated_payload["tags"] = ["noodles", "spicy", "dinner"]
    updated_payload["ingredients"] = [
        *updated_payload["ingredients"],
        {
            "item": "sichuan peppercorns",
            "quantity": "1",
            "unit": "tsp",
            "preparation": "toasted",
            "optional": False,
            "source_evidence": ["transcript"],
        },
    ]

    patch_resp = await client.patch(
        f"/v1/items/{item_id}",
        json={
            "title": "Weeknight Sichuan Noodles",
            "summary": "Updated summary with toasted peppercorns.",
            "payload": updated_payload,
        },
        headers=GF_HEADERS,
    )
    assert patch_resp.status_code == 200
    patched = patch_resp.json()
    assert patched["title"] == "Weeknight Sichuan Noodles"
    assert patched["payload"]["title"] == "Weeknight Sichuan Noodles"
    assert patched["summary"] == "Updated summary with toasted peppercorns."
    assert patched["payload"]["summary"] == "Updated summary with toasted peppercorns."
    assert patched["status"] == "ready"
    assert patched["payload"]["missing_information"] == original_missing

    db: Database = engine_app.state.db
    revisions = db.list_item_revisions(item_id)
    assert len(revisions) == 2
    assert revisions[0]["revision_number"] == 1
    assert revisions[0]["edited_by"] == "nico"
    assert revisions[0]["title"] == "Quick Spicy Chili Noodles"
    assert revisions[1]["revision_number"] == 2
    assert revisions[1]["edited_by"] == "gf"
    assert revisions[1]["title"] == "Weeknight Sichuan Noodles"

    old_search = await client.get("/v1/items", params={"q": "Quick"}, headers=NICO_HEADERS)
    assert old_search.json()["items"] == []

    new_search = await client.get("/v1/items", params={"q": "sichuan"}, headers=NICO_HEADERS)
    assert [row["id"] for row in new_search.json()["items"]] == [item_id]

    delete_resp = await client.delete(f"/v1/items/{item_id}", headers=NICO_HEADERS)
    assert delete_resp.status_code == 204
    assert db.list_item_revisions(item_id) == []

    assert (await client.get(f"/v1/items/{item_id}", headers=NICO_HEADERS)).status_code == 404
    assert (await client.delete(f"/v1/items/{item_id}", headers=NICO_HEADERS)).status_code == 404
    assert (await client.get("/v1/items", headers=NICO_HEADERS)).json()["items"] == []
    assert (
        await client.get("/v1/items", params={"q": "sichuan"}, headers=NICO_HEADERS)
    ).json()["items"] == []


async def test_empty_or_noop_patch_does_not_clear_needs_review_or_add_revision(
    engine_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    submit = await client.post(
        "/v1/ingest",
        json={"url": "https://www.instagram.com/reel/Noop_review_01/"},
        headers=NICO_HEADERS,
    )
    job = await poll_job(client, submit.json()["job_id"])
    item_id = job["item_id"]
    assert item_id is not None

    detail = (await client.get(f"/v1/items/{item_id}", headers=NICO_HEADERS)).json()
    assert detail["status"] == "needs_review"

    db: Database = engine_app.state.db
    assert len(db.list_item_revisions(item_id)) == 1

    empty_patch = await client.patch(f"/v1/items/{item_id}", json={}, headers=GF_HEADERS)
    assert empty_patch.status_code == 200
    assert empty_patch.json()["status"] == "needs_review"
    assert len(db.list_item_revisions(item_id)) == 1

    same_patch = await client.patch(
        f"/v1/items/{item_id}",
        json={
            "title": detail["title"],
            "summary": detail["summary"],
            "payload": detail["payload"],
        },
        headers=GF_HEADERS,
    )
    assert same_patch.status_code == 200
    assert same_patch.json()["status"] == "needs_review"
    assert len(db.list_item_revisions(item_id)) == 1


async def test_fts5_search_matches_decomposed_unicode_query(
    engine_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    db: Database = engine_app.state.db
    creme_id = _seed_item(
        db,
        canonical_source_id="ig_reel:CremeBrulee1",
        title="Cr\u00e8me br\u00fbl\u00e9e",
        summary="Vanilla custard with caramelized sugar crust.",
        ingredients=[Ingredient(item="heavy cream")],
        steps=[RecipeStep(step_number=1, instruction="Bake in a water bath.")],
        tools=["ramekin"],
        tags=["dessert"],
        created_by="nico",
    )
    jalapeno_id = _seed_item(
        db,
        canonical_source_id="ig_reel:JalapenoSalsa1",
        title=unicodedata.normalize("NFD", "Jalape\u00f1o Salsa"),
        summary="Bright roasted salsa.",
        ingredients=[Ingredient(item=unicodedata.normalize("NFD", "jalape\u00f1o"))],
        steps=[RecipeStep(step_number=1, instruction="Blend until smooth.")],
        tools=["blender"],
        tags=["salsa"],
        created_by="gf",
    )

    creme_nfd = unicodedata.normalize("NFD", "Cr\u00e8me")
    creme_resp = await client.get("/v1/items", params={"q": creme_nfd}, headers=NICO_HEADERS)
    assert creme_resp.status_code == 200
    assert [item["id"] for item in creme_resp.json()["items"]] == [creme_id]

    jalapeno_resp = await client.get(
        "/v1/items",
        params={"q": "Jalape\u00f1o"},
        headers=NICO_HEADERS,
    )
    assert jalapeno_resp.status_code == 200
    assert [item["id"] for item in jalapeno_resp.json()["items"]] == [jalapeno_id]


def test_init_db_rebuilds_legacy_nfd_fts_index_and_handles_combining_marks(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "engine.db"
    db = Database(db_path)
    db.init_db()

    yogurt_id = _seed_item(
        db,
        canonical_source_id="ig_reel:YogurtLegacy1",
        title="\u0419\u043e\u0433\u0443\u0440\u0442",
        summary="Thick strained yogurt.",
        ingredients=[Ingredient(item="milk")],
        steps=[RecipeStep(step_number=1, instruction="Culture overnight.")],
        tools=["pot"],
        tags=["breakfast"],
        created_by="nico",
    )
    combining_id = _seed_item(
        db,
        canonical_source_id="ig_reel:CombiningMark1",
        title="a\u0323\u0301b tart",
        summary="Tart with persistent combining marks.",
        ingredients=[Ingredient(item="flour")],
        steps=[RecipeStep(step_number=1, instruction="Bake.")],
        tools=["pan"],
        tags=["pastry"],
        created_by="gf",
    )

    # Simulate a legacy pre-NFC FTS5 row with user_version=0
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("DELETE FROM items_fts WHERE item_id = ?", (yogurt_id,))
        conn.execute(
            "INSERT INTO items_fts (item_id, title, summary, search_text) VALUES (?, ?, ?, ?)",
            (
                yogurt_id,
                unicodedata.normalize("NFD", "\u0419\u043e\u0433\u0443\u0440\u0442"),
                "Thick strained yogurt.",
                "milk pot breakfast",
            ),
        )
        conn.execute("PRAGMA user_version = 0;")
        conn.commit()
    finally:
        conn.close()

    # Before rebuild, NFC query misses the NFD-indexed Cyrillic title
    assert db.list_items(q="\u0419\u043e\u0433\u0443\u0440\u0442") == []

    # Re-initializing rebuilds items_fts to NFC and bumps user_version
    db.init_db()

    check_conn = sqlite3.connect(db_path)
    try:
        assert check_conn.execute("PRAGMA user_version;").fetchone()[0] == 2
    finally:
        check_conn.close()

    assert [item.id for item in db.list_items(q="\u0419\u043e\u0433\u0443\u0440\u0442")] == [yogurt_id]
    assert [
        item.id
        for item in db.list_items(q=unicodedata.normalize("NFD", "\u0419\u043e\u0433\u0443\u0440\u0442"))
    ] == [yogurt_id]
    assert [item.id for item in db.list_items(q="a\u0323\u0301b")] == [combining_id]
    assert db.list_items(q="\u0301") == []
