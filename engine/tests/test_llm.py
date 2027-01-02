"""Unit tests for stage mock config and structured LLM providers."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from engine.adapters.mock import MockInstagramAdapter
from engine.adapters.router import AdapterRouter
from engine.config import Settings
from engine.extractors.mock_recipe import MockRecipeExtractor
from engine.extractors.recipe import RecipeExtractor
from engine.extractors.registry import ExtractorRegistry
from engine.llm import (
    LLMConnectionError,
    LLMResponseError,
    OllamaProvider,
    OpenAICompatibleProvider,
    build_llm_provider,
    strip_markdown_fences,
)
from engine.models import RecipePayload


def test_stage_mock_settings_override_and_empty_string_fallback(tmp_path: Path) -> None:
    inherited = Settings(
        _env_file=None,
        data_dir=tmp_path,
        mock_extraction=True,
        mock_adapter="",
        mock_extractor="   ",
    )
    assert inherited.mock_adapter is None
    assert inherited.mock_extractor is None
    assert inherited.use_mock_adapter is True
    assert inherited.use_mock_extractor is True
    assert inherited.llm_timeout_seconds == 120.0

    mixed = Settings(
        _env_file=None,
        data_dir=tmp_path,
        mock_extraction=True,
        mock_adapter=True,
        mock_extractor=False,
        llm_timeout_seconds=45.0,
    )
    assert mixed.use_mock_adapter is True
    assert mixed.use_mock_extractor is False
    assert mixed.llm_timeout_seconds == 45.0

    router = AdapterRouter.from_settings(mixed)
    _, adapter = router.resolve("https://www.instagram.com/reel/AbC123/")
    assert isinstance(adapter, MockInstagramAdapter)

    registry = ExtractorRegistry.from_settings(mixed)
    assert isinstance(registry.get("recipe"), RecipeExtractor)

    all_mock = Settings(_env_file=None, data_dir=tmp_path, mock_extraction=False, mock_extractor=True)
    assert isinstance(ExtractorRegistry.from_settings(all_mock).get("recipe"), MockRecipeExtractor)


def test_provider_selection_is_independent_of_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(_env_file=None, llm_api_key="test-key")
    assert isinstance(build_llm_provider(settings), OllamaProvider)
    monkeypatch.setenv("LLM_PROVIDER", "openai_compatible")
    assert isinstance(build_llm_provider(Settings(_env_file=None)), OpenAICompatibleProvider)
    monkeypatch.setenv("LLM_PROVIDER", "typo")
    with pytest.raises(ValueError, match="llm_provider"):
        Settings(_env_file=None)


@pytest.mark.parametrize(
    ("overrides", "error"),
    [
        ({"llm_base_url": "localhost:11434"}, "LLM_BASE_URL"),
        ({"llm_base_url": "http://localhost:11434/v1/"}, "LLM_PROVIDER=openai_compatible"),
        ({"llm_base_url": "https://bad host"}, "LLM_BASE_URL"),
        ({"llm_model": " "}, "LLM_MODEL"),
    ],
)
def test_invalid_provider_settings_fail_when_building_real_extractor(
    overrides: dict[str, str], error: str
) -> None:
    settings = Settings(_env_file=None, mock_extractor=False, **overrides)
    with pytest.raises(ValueError, match=error):
        ExtractorRegistry.from_settings(settings)


async def test_ollama_api_chat_request_and_response() -> None:
    captured: dict[str, Any] = {}
    schema = RecipePayload.model_json_schema()

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={"message": {"role": "assistant", "content": '{"title": "Soup"}'}},
        )

    client = OllamaProvider(
        base_url="http://homelab.local:11434/",
        model="gemma4:e4b",
        transport=httpx.MockTransport(handler),
    )

    result = await client.complete_json(
        [{"role": "user", "content": "Extract recipe"}],
        json_schema=schema,
        schema_name="recipe_payload",
    )

    assert result == '{"title": "Soup"}'
    assert captured["url"] == "http://homelab.local:11434/api/chat"
    assert "authorization" not in {k.lower() for k in captured["headers"]}
    system, user = captured["body"].pop("messages")
    assert system["role"] == "system"
    assert json.loads(system["content"].splitlines()[-1]) == schema
    assert user == {"role": "user", "content": "Extract recipe"}
    assert captured["body"] == {
        "model": "gemma4:e4b",
        "format": schema,
        "stream": False,
        "options": {"temperature": 0},
    }


async def test_openai_compat_with_api_key_appends_v1_and_sets_bearer_and_strict_schema() -> None:
    captured: dict[str, Any] = {}
    schema = RecipePayload.model_json_schema()
    original_schema_snapshot = json.dumps(schema, sort_keys=True)

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": '{"title": "Garlic Pasta"}',
                        }
                    }
                ]
            },
        )

    client = OpenAICompatibleProvider(
        base_url="https://api.example.com",
        model="gpt-4o-mini",
        api_key="sk-secret-value-123",
        transport=httpx.MockTransport(handler),
    )

    result = await client.complete_json(
        [{"role": "user", "content": "Extract"}],
        json_schema=schema,
        schema_name="recipe_payload",
    )

    assert result == '{"title": "Garlic Pasta"}'
    assert captured["url"] == "https://api.example.com/v1/chat/completions"
    assert captured["headers"]["authorization"] == "Bearer sk-secret-value-123"
    assert captured["body"]["temperature"] == 0
    response_format = captured["body"]["response_format"]
    assert response_format["type"] == "json_schema"
    assert response_format["json_schema"]["name"] == "recipe_payload"
    assert response_format["json_schema"]["strict"] is True
    strict_schema = response_format["json_schema"]["schema"]
    assert strict_schema["additionalProperties"] is False
    assert set(strict_schema["required"]) == set(strict_schema["properties"].keys())
    assert strict_schema["$defs"]["Ingredient"]["additionalProperties"] is False

    def _assert_no_default(node: Any) -> None:
        if isinstance(node, dict):
            assert "default" not in node
            for value in node.values():
                _assert_no_default(value)
        elif isinstance(node, list):
            for item in node:
                _assert_no_default(item)

    _assert_no_default(strict_schema)
    # Caller's schema was not mutated in place.
    assert json.dumps(schema, sort_keys=True) == original_schema_snapshot


async def test_strict_openai_schema_preserves_property_and_def_named_default() -> None:
    captured: dict[str, Any] = {}
    schema = {
        "type": "object",
        "$defs": {
            "default": {
                "type": "object",
                "properties": {"label": {"type": "string", "default": "x"}},
            }
        },
        "properties": {
            "default": {"type": "string", "default": "fallback"},
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"default": "ok"}'}}]},
        )

    client = OpenAICompatibleProvider(
        base_url="https://api.example.com/v1",
        model="gpt-4o-mini",
        api_key="sk-test",
        transport=httpx.MockTransport(handler),
    )
    await client.complete_json([{"role": "user", "content": "hi"}], json_schema=schema)

    strict_schema = captured["body"]["response_format"]["json_schema"]["schema"]
    assert "default" in strict_schema["properties"]
    assert "default" not in strict_schema["properties"]["default"]
    assert strict_schema["required"] == ["default"]
    assert "default" in strict_schema["$defs"]
    assert "default" not in strict_schema["$defs"]["default"]["properties"]["label"]


async def test_openai_compat_v1_base_url_without_api_key_omits_auth_header() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"ok": true}'}}]},
        )

    client = OpenAICompatibleProvider(
        base_url="http://localhost:11434/v1/",
        model="gemma4:e4b",
        transport=httpx.MockTransport(handler),
    )

    result = await client.complete_json(
        [{"role": "user", "content": "hi"}],
        json_schema={"type": "object", "properties": {"ok": {"type": "boolean"}}},
    )

    assert result == '{"ok": true}'
    assert captured["url"] == "http://localhost:11434/v1/chat/completions"
    assert "authorization" not in {k.lower() for k in captured["headers"]}


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('```json\n{"title": "Pasta"}\n```', '{"title": "Pasta"}'),
        ('```\n{"title": "Pasta"}\n```', '{"title": "Pasta"}'),
        ('  ```JSON\r\n{"title": "Pasta"}\r\n```  ', '{"title": "Pasta"}'),
        ('{"title": "Pasta"}', '{"title": "Pasta"}'),
    ],
)
def test_strip_markdown_fences(raw: str, expected: str) -> None:
    assert strip_markdown_fences(raw) == expected


async def test_complete_json_strips_markdown_fences_from_provider_response() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"message": {"content": '```json\n{"title": "Tacos"}\n```'}},
        )

    client = OllamaProvider(
        base_url="http://localhost:11434",
        model="gemma4:e4b",
        transport=httpx.MockTransport(handler),
    )
    output = await client.complete_json(
        [{"role": "user", "content": "hi"}],
        json_schema={"type": "object"},
    )
    assert output == '{"title": "Tacos"}'


async def test_timeout_and_connection_errors_raise_llm_connection_error() -> None:
    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    timeout_client = OllamaProvider(
        base_url="http://localhost:11434",
        model="gemma4:e4b",
        timeout_seconds=12.5,
        transport=httpx.MockTransport(timeout_handler),
    )
    with pytest.raises(LLMConnectionError, match=r"timed out after 12.5s .*/api/chat, ReadTimeout"):
        await timeout_client.complete_json(
            [{"role": "user", "content": "hi"}],
            json_schema={"type": "object"},
        )

    secret = "sk-super-secret-connection-key"

    def connect_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"failed with {secret}", request=request)

    connect_client = OpenAICompatibleProvider(
        base_url="https://api.example.com/v1",
        model="gpt-4o-mini",
        api_key=secret,
        transport=httpx.MockTransport(connect_handler),
    )
    with pytest.raises(LLMConnectionError) as exc_info:
        await connect_client.complete_json(
            [{"role": "user", "content": "hi"}],
            json_schema={"type": "object"},
        )
    assert secret not in str(exc_info.value)
    assert secret not in repr(connect_client)


async def test_http_error_and_invalid_envelope_raise_llm_response_error_without_leaking_key() -> None:
    secret = "sk-never-leak-this-key-999"

    def error_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text=f"Invalid API key provided: {secret}")

    client = OpenAICompatibleProvider(
        base_url="https://api.example.com/v1",
        model="gpt-4o-mini",
        api_key=secret,
        transport=httpx.MockTransport(error_handler),
    )
    with pytest.raises(LLMResponseError, match="HTTP 401") as exc_info:
        await client.complete_json(
            [{"role": "user", "content": "hi"}],
            json_schema={"type": "object"},
        )
    assert secret not in str(exc_info.value)

    empty_client = OllamaProvider(
        base_url="http://localhost:11434",
        model="gemma4:e4b",
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"message": {"content": "   "}})),
    )
    with pytest.raises(LLMResponseError, match="content"):
        await empty_client.complete_json(
            [{"role": "user", "content": "hi"}],
            json_schema={"type": "object"},
        )

    non_json_client = OllamaProvider(
        base_url="http://localhost:11434",
        model="gemma4:e4b",
        transport=httpx.MockTransport(lambda _: httpx.Response(200, text="<html>bad gateway</html>")),
    )
    with pytest.raises(LLMResponseError, match="invalid JSON"):
        await non_json_client.complete_json(
            [{"role": "user", "content": "hi"}],
            json_schema={"type": "object"},
        )
