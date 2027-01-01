"""Unit and API integration tests for RecipeExtractor."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from conftest import NICO_HEADERS, make_settings, poll_job
from engine.extractors.base import UnusableContentError
from engine.extractors.recipe import RecipeExtractor
from engine.extractors.validation import compute_recipe_status
from engine.llm import LLMResponseError, StructuredLLMClient
from engine.main import create_app
from engine.models import EvidenceRecord


def _sample_evidence(**overrides: Any) -> EvidenceRecord:
    defaults: dict[str, Any] = {
        "id": "ev-1",
        "canonical_source_id": "ig_reel:Pasta123",
        "platform": "instagram_reel",
        "extraction_mode": "mock",
        "source_url": "https://www.instagram.com/reel/Pasta123/",
        "title": "Crispy Garlic Butter Pasta",
        "description": "Weeknight garlic butter pasta with parmesan.",
        "transcript": "Boil 8 oz spaghetti for 8 minutes. Melt 4 tbsp butter in a skillet and cook 5 cloves minced garlic for 2 minutes at 325F.",
        "ocr_text": "8 oz spaghetti | 4 tbsp butter | 5 cloves garlic | 1/2 cup parmesan",
        "thumbnail_url": "https://cdn.example.com/Pasta123.jpg",
        "created_at": "2026-01-01T00:00:00.000000Z",
    }
    defaults.update(overrides)
    return EvidenceRecord(**defaults)


def _ready_recipe_dict() -> dict[str, Any]:
    return {
        "title": "Crispy Garlic Butter Pasta",
        "summary": "Weeknight spaghetti tossed in garlic butter and parmesan.",
        "ingredients": [
            {
                "item": "spaghetti",
                "quantity": "8",
                "unit": "oz",
                "preparation": None,
                "optional": False,
                "source_evidence": ["transcript", "onscreen_text"],
            },
            {
                "item": "unsalted butter",
                "quantity": "4",
                "unit": "tbsp",
                "preparation": None,
                "optional": False,
                "source_evidence": ["onscreen_text"],
            },
            {
                "item": "garlic",
                "quantity": "5",
                "unit": "cloves",
                "preparation": "minced",
                "optional": False,
                "source_evidence": ["transcript", "onscreen_text"],
            },
        ],
        "steps": [
            {
                "step_number": 1,
                "instruction": "Boil spaghetti in salted water until al dente.",
                "time_seconds": 480,
                "temperature_f": None,
                "tool": "large pot",
                "source_evidence": ["transcript"],
            },
            {
                "step_number": 2,
                "instruction": "Melt butter in a skillet and cook minced garlic until golden.",
                "time_seconds": 120,
                "temperature_f": 325,
                "tool": "skillet",
                "source_evidence": ["transcript"],
            },
        ],
        "tools": ["large pot", "skillet"],
        "tags": ["pasta", "weeknight"],
        "missing_information": [],
        "confidence": "high",
    }


def _ollama_sequence_client(
    responses: list[str],
    *,
    recorded_bodies: list[dict[str, Any]] | None = None,
) -> StructuredLLMClient:
    iterator = iter(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        if recorded_bodies is not None:
            recorded_bodies.append(body)
        content = next(iterator)
        return httpx.Response(200, json={"message": {"role": "assistant", "content": content}})

    return StructuredLLMClient(
        base_url="http://localhost:11434",
        model="gemma4:e4b",
        transport=httpx.MockTransport(handler),
    )


async def test_happy_path_extracts_ready_recipe(tmp_path: Path) -> None:
    recorded: list[dict[str, Any]] = []
    client = _ollama_sequence_client([json.dumps(_ready_recipe_dict())], recorded_bodies=recorded)
    extractor = RecipeExtractor(make_settings(tmp_path, mock_extractor=False), llm_client=client)

    payload = await extractor.extract(_sample_evidence())

    assert len(recorded) == 1
    assert payload.title == "Crispy Garlic Butter Pasta"
    assert len(payload.ingredients) == 3
    assert len(payload.steps) == 2
    assert payload.steps[0].time_seconds == 480
    assert payload.steps[1].temperature_f == 325
    assert payload.tools == ["large pot", "skillet"]
    assert payload.tags == ["pasta", "weeknight"]
    assert compute_recipe_status(payload) == "ready"


async def test_incomplete_recipe_maps_to_needs_review(tmp_path: Path) -> None:
    incomplete = {
        "title": "Quick Chili Noodles",
        "summary": "Fast noodles with eyeballed sauce.",
        "ingredients": [
            {
                "item": "noodles",
                "quantity": None,
                "unit": None,
                "preparation": None,
                "optional": False,
                "source_evidence": ["transcript"],
            },
            {
                "item": "chili oil",
                "quantity": None,
                "unit": None,
                "preparation": None,
                "optional": False,
                "source_evidence": ["transcript", "onscreen_text"],
            },
        ],
        "steps": [
            {
                "step_number": 1,
                "instruction": "Boil noodles and toss with chili oil.",
                "time_seconds": None,
                "temperature_f": None,
                "tool": "saucepan",
                "source_evidence": ["transcript"],
            }
        ],
        "tools": ["saucepan"],
        "tags": ["noodles", "quick"],
        "missing_information": ["Exact noodle weight and chili oil amount were not stated."],
        "confidence": "low",
    }
    client = _ollama_sequence_client([json.dumps(incomplete)])
    extractor = RecipeExtractor(make_settings(tmp_path, mock_extractor=False), llm_client=client)

    payload = await extractor.extract(_sample_evidence(title="Quick Chili Noodles"))

    assert payload.confidence == "low"
    assert payload.missing_information == ["Exact noodle weight and chili oil amount were not stated."]
    assert compute_recipe_status(payload) == "needs_review"


async def test_validation_retry_recovers_from_malformed_json(tmp_path: Path) -> None:
    recorded: list[dict[str, Any]] = []
    client = _ollama_sequence_client(
        ['{"title": "Broken JSON",', json.dumps(_ready_recipe_dict())],
        recorded_bodies=recorded,
    )
    extractor = RecipeExtractor(make_settings(tmp_path, mock_extractor=False), llm_client=client)

    payload = await extractor.extract(_sample_evidence())

    assert payload.title == "Crispy Garlic Butter Pasta"
    assert len(recorded) == 2
    retry_messages = recorded[1]["messages"]
    assert retry_messages[-2] == {"role": "assistant", "content": '{"title": "Broken JSON",'}
    assert "Invalid JSON" in retry_messages[-1]["content"]


@pytest.mark.parametrize(
    ("bad_payload", "expected_error_token"),
    [
        (
            {
                **_ready_recipe_dict(),
                "steps": [
                    {**_ready_recipe_dict()["steps"][0], "time_seconds": "eight minutes"},
                    _ready_recipe_dict()["steps"][1],
                ],
            },
            "time_seconds",
        ),
        (
            {"title": "Crispy Garlic Butter Pasta"},
            "ingredients",
        ),
    ],
)
async def test_validation_retry_recovers_from_schema_error(
    tmp_path: Path,
    bad_payload: dict[str, Any],
    expected_error_token: str,
) -> None:
    recorded: list[dict[str, Any]] = []
    client = _ollama_sequence_client(
        [json.dumps(bad_payload), json.dumps(_ready_recipe_dict())],
        recorded_bodies=recorded,
    )
    extractor = RecipeExtractor(make_settings(tmp_path, mock_extractor=False), llm_client=client)

    payload = await extractor.extract(_sample_evidence())

    assert payload.steps[0].time_seconds == 480
    assert len(recorded) == 2
    assert set(recorded[0]["format"]["required"]) >= {"title", "ingredients", "steps"}
    assert expected_error_token in recorded[1]["messages"][-1]["content"]


async def test_validation_retry_raises_after_second_failure(tmp_path: Path) -> None:
    recorded: list[dict[str, Any]] = []
    client = _ollama_sequence_client(["not json at all", "still not json"], recorded_bodies=recorded)
    extractor = RecipeExtractor(make_settings(tmp_path, mock_extractor=False), llm_client=client)

    with pytest.raises(LLMResponseError, match="2 attempts"):
        await extractor.extract(_sample_evidence())

    assert len(recorded) == 2


async def test_empty_evidence_fails_fast_without_calling_llm(tmp_path: Path) -> None:
    called = False

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={"message": {"content": "{}"}})

    client = StructuredLLMClient(
        base_url="http://localhost:11434",
        model="gemma4:e4b",
        transport=httpx.MockTransport(handler),
    )
    extractor = RecipeExtractor(make_settings(tmp_path, mock_extractor=False), llm_client=client)

    empty_evidence = _sample_evidence(title="  ", description="", transcript="\n", ocr_text="\t")
    with pytest.raises(UnusableContentError, match="no usable text"):
        await extractor.extract(empty_evidence)

    assert called is False


async def test_non_recipe_output_raises_unusable_in_one_attempt(tmp_path: Path) -> None:
    recorded: list[dict[str, Any]] = []
    non_recipe = {
        "title": "Weekend Cat Zoomies",
        "summary": "A video of a cat running around.",
        "ingredients": [],
        "steps": [],
        "tools": [],
        "tags": [],
        "missing_information": ["Video shows a pet, not a cooking recipe."],
        "confidence": "low",
    }
    client = _ollama_sequence_client([json.dumps(non_recipe)], recorded_bodies=recorded)
    extractor = RecipeExtractor(make_settings(tmp_path, mock_extractor=False), llm_client=client)

    with pytest.raises(UnusableContentError, match="pet, not a cooking recipe"):
        await extractor.extract(
            _sample_evidence(
                title="Weekend Cat Zoomies",
                description="My cat sprinting at 3am",
                transcript="Look at him go",
                ocr_text="3AM ZOOMIES",
            )
        )

    assert len(recorded) == 1


async def test_defensive_normalization_maps_aliases_trims_and_renumbers_steps(tmp_path: Path) -> None:
    quirky = {
        "title": "  Crispy Garlic Butter Pasta  ",
        "summary": "  Rich weeknight pasta. ",
        "ingredients": [
            {
                "item": "  spaghetti ",
                "quantity": 8,
                "unit": " oz ",
                "preparation": "   ",
                "optional": False,
                "source_evidence": ["caption", "OCR", "on_screen_text", "unknown_tag", "audio"],
            },
            {
                "item": "   ",
                "quantity": None,
                "unit": None,
                "source_evidence": ["caption"],
            },
        ],
        "steps": [
            {
                "step_number": 5,
                "instruction": "  Boil pasta until al dente.  ",
                "time_seconds": 480,
                "tool": "  ",
                "source_evidence": ["audio", "bogus"],
            },
            {
                "step_number": 6,
                "instruction": "   ",
                "source_evidence": ["ocr"],
            },
            {
                "step_number": 9,
                "instruction": " Toss with garlic butter. ",
                "tool": " skillet ",
                "source_evidence": "caption",
            },
        ],
        "tools": [" skillet ", "  "],
        "tags": [" pasta ", ""],
        "missing_information": ["   "],
        "confidence": " High ",
    }
    client = _ollama_sequence_client([json.dumps(quirky)])
    extractor = RecipeExtractor(make_settings(tmp_path, mock_extractor=False), llm_client=client)

    payload = await extractor.extract(_sample_evidence())

    assert payload.title == "Crispy Garlic Butter Pasta"
    assert payload.summary == "Rich weeknight pasta."
    assert payload.confidence == "high"
    assert len(payload.ingredients) == 1
    assert payload.ingredients[0].item == "spaghetti"
    assert payload.ingredients[0].quantity == "8"
    assert payload.ingredients[0].unit == "oz"
    assert payload.ingredients[0].preparation is None
    assert payload.ingredients[0].source_evidence == ["description", "onscreen_text", "transcript"]
    assert [step.step_number for step in payload.steps] == [1, 2]
    assert payload.steps[0].instruction == "Boil pasta until al dente."
    assert payload.steps[0].tool is None
    assert payload.steps[0].source_evidence == ["transcript"]
    assert payload.steps[1].instruction == "Toss with garlic butter."
    assert payload.steps[1].tool == "skillet"
    assert payload.steps[1].source_evidence == ["description"]
    assert payload.tools == ["skillet"]
    assert payload.tags == ["pasta"]
    assert payload.missing_information == []


@pytest.mark.parametrize("openai_compatible", [False, True])
async def test_api_end_to_end_with_mock_adapter_and_real_extractor(
    openai_compatible: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def llm_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        if openai_compatible:
            assert request.url.path == "/v1/chat/completions"
            assert request.headers["authorization"] == "Bearer test-key"
            schema = body["response_format"]["json_schema"]["schema"]
        else:
            assert request.url.path == "/api/chat"
            schema = body["format"]
        system = body["messages"][0]
        assert system["role"] == "system"
        assert json.loads(system["content"].splitlines()[-1]) == schema
        user_prompt = body["messages"][1]["content"]
        if "Cat Zoomies" in user_prompt:
            payload = {
                "title": "Weekend Cat Zoomies",
                "summary": "Not a recipe.",
                "ingredients": [],
                "steps": [],
                "tools": [],
                "tags": [],
                "missing_information": ["Content is about a cat, not food."],
                "confidence": "low",
            }
        elif "Chili Noodles" in user_prompt:
            payload = {
                "title": "Quick Spicy Chili Noodles",
                "summary": "Fast pantry noodles with missing quantities.",
                "ingredients": [
                    {"item": "noodles", "quantity": None, "unit": None, "source_evidence": ["transcript"]},
                    {"item": "chili oil", "quantity": None, "unit": None, "source_evidence": ["ocr"]},
                ],
                "steps": [
                    {"step_number": 1, "instruction": "Boil noodles and toss with chili oil.", "source_evidence": ["transcript"]}
                ],
                "tools": ["saucepan"],
                "tags": ["noodles", "spicy"],
                "missing_information": ["Exact noodle weight and chili oil amounts were eyeballed."],
                "confidence": "low",
            }
        else:
            payload = _ready_recipe_dict()
        reply = {"message": {"role": "assistant", "content": json.dumps(payload)}}
        return httpx.Response(200, json={"choices": [reply]} if openai_compatible else reply)

    mock_transport = httpx.MockTransport(llm_handler)
    original_from_settings = StructuredLLMClient.from_settings

    def patched_from_settings(cls: type[StructuredLLMClient], settings: Any, **kwargs: Any) -> StructuredLLMClient:
        kwargs.setdefault("transport", mock_transport)
        return original_from_settings(settings, **kwargs)

    monkeypatch.setattr(StructuredLLMClient, "from_settings", classmethod(patched_from_settings))

    settings = make_settings(
        tmp_path,
        mock_extraction=False,
        llm_api_key="test-key" if openai_compatible else "",
        mock_adapter=True,
        mock_extractor=False,
    )
    app = create_app(settings)
    assert isinstance(app.state.extractor_registry.get("recipe"), RecipeExtractor)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Ready recipe
            ready_submit = await client.post(
                "/v1/ingest",
                json={"url": "https://www.instagram.com/reel/OllamaReady1/"},
                headers=NICO_HEADERS,
            )
            assert ready_submit.status_code == 202
            ready_job = await poll_job(client, ready_submit.json()["job_id"])
            assert ready_job["status"] == "succeeded"
            assert ready_job["item_id"] is not None
            ready_item = (await client.get(f"/v1/items/{ready_job['item_id']}", headers=NICO_HEADERS)).json()
            assert ready_item["status"] == "ready"
            assert ready_item["title"] == "Crispy Garlic Butter Pasta"

            # 2. Needs review recipe
            review_submit = await client.post(
                "/v1/ingest",
                json={"url": "https://www.instagram.com/reel/noodles_review_99/"},
                headers=NICO_HEADERS,
            )
            assert review_submit.status_code == 202
            review_job = await poll_job(client, review_submit.json()["job_id"])
            assert review_job["status"] == "succeeded"
            assert review_job["item_id"] is not None
            review_item = (await client.get(f"/v1/items/{review_job['item_id']}", headers=NICO_HEADERS)).json()
            assert review_item["status"] == "needs_review"
            assert len(review_item["payload"]["missing_information"]) == 1

            # 3. Unusable non-recipe fails cleanly without creating an item
            unusable_submit = await client.post(
                "/v1/ingest",
                json={"url": "https://www.instagram.com/reel/cat_unusable_99/"},
                headers=NICO_HEADERS,
            )
            assert unusable_submit.status_code == 202
            unusable_job = await poll_job(client, unusable_submit.json()["job_id"])
            assert unusable_job["status"] == "failed"
            assert unusable_job["stage"] == "failed"
            assert unusable_job["item_id"] is None
            assert "cat" in (unusable_job["error_message"] or "").lower()

            items_list = (await client.get("/v1/items", headers=NICO_HEADERS)).json()["items"]
            assert len(items_list) == 2
