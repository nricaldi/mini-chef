"""Provider-agnostic async client for structured JSON LLM completions."""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from copy import deepcopy
import json
import math
import re
from typing import Any, Protocol

import httpx

from engine.config import Settings

_FENCE_RE = re.compile(
    r"^```\s*(?:[a-zA-Z0-9_-]+\s+)?(.*?)\s*```$",
    flags=re.DOTALL,
)
_MAX_ERROR_SNIPPET_CHARS = 300


class LLMError(RuntimeError):
    """Base error raised by the structured LLM client."""


class LLMConnectionError(LLMError):
    """Raised when the LLM endpoint cannot be reached or times out."""


class LLMResponseError(LLMError):
    """Raised when the LLM endpoint returns an HTTP or envelope error."""


def strip_markdown_fences(text: str) -> str:
    """Strip an optional outer markdown code fence (e.g. ```json ... ```)."""
    stripped = text.strip()
    if not stripped.startswith("```"):
        return stripped
    match = _FENCE_RE.match(stripped)
    if match:
        return match.group(1).strip()
    return stripped


def _to_strict_openai_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of a JSON schema compatible with OpenAI strict json_schema mode."""
    result = deepcopy(schema)

    def _walk_schema(node: Any) -> None:
        if not isinstance(node, dict):
            return
        node.pop("default", None)
        properties = node.get("properties")
        if node.get("type") == "object" and isinstance(properties, dict):
            node["additionalProperties"] = False
            node["required"] = list(properties.keys())
        if isinstance(properties, dict):
            for prop_schema in properties.values():
                _walk_schema(prop_schema)
        for defs_key in ("$defs", "definitions"):
            defs = node.get(defs_key)
            if isinstance(defs, dict):
                for def_schema in defs.values():
                    _walk_schema(def_schema)
        items = node.get("items")
        if isinstance(items, dict):
            _walk_schema(items)
        elif isinstance(items, list):
            for item_schema in items:
                _walk_schema(item_schema)
        for combiner in ("anyOf", "oneOf", "allOf", "prefixItems"):
            branches = node.get(combiner)
            if isinstance(branches, list):
                for branch in branches:
                    _walk_schema(branch)
        additional = node.get("additionalProperties")
        if isinstance(additional, dict):
            _walk_schema(additional)

    _walk_schema(result)
    return result


def _extract_text_content(content: Any) -> str | None:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if (
                isinstance(item, dict)
                and item.get("type") == "text"
                and isinstance(item.get("text"), str)
            ):
                parts.append(item["text"])
        if parts:
            return "".join(parts)
    return None


class LLMProvider(Protocol):
    async def complete_json(
        self,
        messages: Sequence[dict[str, str]],
        *,
        json_schema: dict[str, Any],
        schema_name: str = "response",
    ) -> str: ...


def _schema_messages(
    messages: Sequence[dict[str, str]], schema: dict[str, Any]
) -> list[dict[str, str]]:
    # Constrained decoding can enforce a grammar without showing it to the model.
    # Keep the prompt in sync with the wire schema, including strict required fields.
    instruction = (
        "Return one compact JSON object matching this schema, without extra whitespace:\n"
        + json.dumps(schema, separators=(",", ":"))
    )
    msg_list = [dict(message) for message in messages]
    if msg_list and msg_list[0]["role"] == "system":
        msg_list[0]["content"] += "\n\n" + instruction
    else:
        msg_list.insert(0, {"role": "system", "content": instruction})
    return msg_list


class _HTTPProvider(ABC):
    route: str

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str = "",
        timeout_seconds: float = 120.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.strip().rstrip("/")
        self._model = model.strip()
        self._api_key = api_key.strip()
        try:
            url = httpx.URL(self._base_url)
        except httpx.InvalidURL:
            raise ValueError("Invalid LLM_BASE_URL.") from None
        if (
            url.scheme not in ("http", "https")
            or not url.host
            or "%" in url.host
            or (url.port is not None and not 0 < url.port <= 65535)
            or url.userinfo
            or "?" in self._base_url
            or "#" in self._base_url
        ):
            raise ValueError("LLM_BASE_URL must be an HTTP(S) base URL without credentials, query or fragment.")
        if not self._model:
            raise ValueError("LLM_MODEL must not be empty.")
        timeout = float(timeout_seconds)
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout_seconds must be a positive finite number.")
        self._timeout_seconds = timeout
        self._transport = transport
        self._endpoint = self._endpoint_url(self._base_url)

    @abstractmethod
    def _endpoint_url(self, base_url: str) -> str: ...

    def _redact_secret(self, text: str) -> str:
        if not self._api_key:
            return text
        return text.replace(self._api_key, "[REDACTED]")

    @abstractmethod
    def _payload(
        self, messages: Sequence[dict[str, str]], schema: dict[str, Any], name: str
    ) -> dict[str, Any]: ...

    @abstractmethod
    def _message(self, data: dict[str, Any]) -> Any: ...

    def _parse_response_content(self, data: Any) -> str:
        if not isinstance(data, dict):
            raise LLMResponseError("LLM response envelope must be a JSON object.")
        message = self._message(data)
        raw_content = message.get("content") if isinstance(message, dict) else None
        text = _extract_text_content(raw_content)
        if text is None or not text.strip():
            raise LLMResponseError("LLM response did not contain message content.")

        cleaned = strip_markdown_fences(text)
        if not cleaned:
            raise LLMResponseError("LLM response content was empty.")
        return cleaned

    async def complete_json(
        self,
        messages: Sequence[dict[str, str]],
        *,
        json_schema: dict[str, Any],
        schema_name: str = "response",
    ) -> str:
        """Send chat messages requesting JSON matching json_schema and return cleaned content."""
        headers = {}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        payload = self._payload(messages, json_schema, schema_name)

        try:
            async with httpx.AsyncClient(
                timeout=self._timeout_seconds,
                transport=self._transport,
            ) as client:
                response = await client.post(
                    self._endpoint,
                    headers=headers,
                    json=payload,
                )
        except httpx.TimeoutException as exc:
            raise LLMConnectionError(
                f"LLM request timed out after {self._timeout_seconds:g}s "
                f"({self.route}, {type(exc).__name__})."
            ) from exc
        except httpx.HTTPError as exc:
            detail = self._redact_secret(str(exc)).strip() or exc.__class__.__name__
            raise LLMConnectionError(f"LLM request failed: {detail}") from exc

        if response.status_code < 200 or response.status_code >= 300:
            snippet = self._redact_secret(response.text.strip())
            if len(snippet) > _MAX_ERROR_SNIPPET_CHARS:
                snippet = snippet[:_MAX_ERROR_SNIPPET_CHARS] + "..."
            if snippet:
                raise LLMResponseError(
                    f"LLM endpoint returned HTTP {response.status_code}: {snippet}"
                )
            raise LLMResponseError(f"LLM endpoint returned HTTP {response.status_code}.")

        try:
            envelope = response.json()
        except ValueError as exc:
            raise LLMResponseError("LLM endpoint returned invalid JSON.") from exc

        return self._parse_response_content(envelope)


class OllamaProvider(_HTTPProvider):
    route = "/api/chat"

    def _endpoint_url(self, base_url: str) -> str:
        if base_url.endswith("/v1"):
            raise ValueError("Remove /v1 from LLM_BASE_URL or set LLM_PROVIDER=openai_compatible.")
        return base_url + self.route

    def _payload(
        self, messages: Sequence[dict[str, str]], schema: dict[str, Any], name: str
    ) -> dict[str, Any]:
        return {
            "model": self._model,
            "messages": _schema_messages(messages, schema),
            "format": schema,
            "stream": False,
            "options": {"temperature": 0},
        }

    def _message(self, data: dict[str, Any]) -> Any:
        return data.get("message")


class OpenAICompatibleProvider(_HTTPProvider):
    route = "/v1/chat/completions"

    def _endpoint_url(self, base_url: str) -> str:
        return base_url.removesuffix("/v1") + self.route

    def _payload(
        self, messages: Sequence[dict[str, str]], schema: dict[str, Any], name: str
    ) -> dict[str, Any]:
        strict = _to_strict_openai_schema(schema)
        return {
            "model": self._model,
            "messages": _schema_messages(messages, strict),
            "temperature": 0,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": name, "strict": True, "schema": strict},
            },
        }

    def _message(self, data: dict[str, Any]) -> Any:
        choices = data.get("choices")
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            return choices[0].get("message")
        return None


def build_llm_provider(
    settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None
) -> LLMProvider:
    provider = OllamaProvider if settings.llm_provider == "ollama" else OpenAICompatibleProvider
    return provider(
        base_url=settings.llm_base_url,
        model=settings.llm_model,
        api_key=settings.llm_api_key,
        timeout_seconds=settings.llm_timeout_seconds,
        transport=transport,
    )
