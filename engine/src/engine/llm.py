"""Provider-agnostic async client for structured JSON LLM completions."""

from collections.abc import Sequence
from copy import deepcopy
import json
import math
import re
from typing import Any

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


class StructuredLLMClient:
    """Async structured JSON client supporting native Ollama and OpenAI-compatible APIs."""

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
        timeout = float(timeout_seconds)
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout_seconds must be a positive finite number.")
        self._timeout_seconds = timeout
        self._transport = transport

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> "StructuredLLMClient":
        return cls(
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            api_key=settings.llm_api_key,
            timeout_seconds=settings.llm_timeout_seconds,
            transport=transport,
        )

    @property
    def base_url(self) -> str:
        return self._base_url

    @property
    def model(self) -> str:
        return self._model

    @property
    def is_openai_compatible(self) -> bool:
        return bool(self._api_key) or self._base_url.endswith("/v1")

    @property
    def endpoint_url(self) -> str:
        if self.is_openai_compatible:
            if self._base_url.endswith("/v1"):
                return f"{self._base_url}/chat/completions"
            return f"{self._base_url}/v1/chat/completions"
        return f"{self._base_url}/api/chat"

    def __repr__(self) -> str:
        return (
            f"StructuredLLMClient(base_url={self._base_url!r}, model={self._model!r}, "
            f"openai_compatible={self.is_openai_compatible}, api_key_set={bool(self._api_key)})"
        )

    def _redact_secret(self, text: str) -> str:
        if not self._api_key:
            return text
        return text.replace(self._api_key, "[REDACTED]")

    def _build_request(
        self,
        messages: Sequence[dict[str, str]],
        *,
        json_schema: dict[str, Any],
        schema_name: str,
    ) -> tuple[str, dict[str, str], dict[str, Any]]:
        headers = {"Content-Type": "application/json"}
        schema = _to_strict_openai_schema(json_schema) if self.is_openai_compatible else json_schema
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

        if self.is_openai_compatible:
            if self._api_key:
                headers["Authorization"] = f"Bearer {self._api_key}"
            payload: dict[str, Any] = {
                "model": self._model,
                "messages": msg_list,
                "temperature": 0,
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {
                        "name": schema_name,
                        "strict": True,
                        "schema": schema,
                    },
                },
            }
            return self.endpoint_url, headers, payload

        payload = {
            "model": self._model,
            "messages": msg_list,
            "format": schema,
            "stream": False,
            "options": {"temperature": 0},
        }
        return self.endpoint_url, headers, payload

    def _parse_response_content(self, data: Any) -> str:
        if not isinstance(data, dict):
            raise LLMResponseError("LLM response envelope must be a JSON object.")

        raw_content: Any = None
        if self.is_openai_compatible:
            choices = data.get("choices")
            if isinstance(choices, list) and choices:
                first = choices[0]
                if isinstance(first, dict):
                    message = first.get("message")
                    if isinstance(message, dict):
                        raw_content = message.get("content")
        else:
            message = data.get("message")
            if isinstance(message, dict):
                raw_content = message.get("content")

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
        if not self._base_url:
            raise LLMError("LLM base URL must not be empty.")
        if not self._model:
            raise LLMError("LLM model must not be empty.")

        endpoint, headers, payload = self._build_request(
            messages,
            json_schema=json_schema,
            schema_name=schema_name,
        )

        try:
            async with httpx.AsyncClient(
                timeout=self._timeout_seconds,
                transport=self._transport,
            ) as client:
                response = await client.post(
                    endpoint,
                    headers=headers,
                    json=payload,
                )
        except httpx.TimeoutException as exc:
            route = "OpenAI-compatible chat/completions" if self.is_openai_compatible else "Ollama /api/chat"
            raise LLMConnectionError(
                f"LLM request timed out after {self._timeout_seconds:g}s "
                f"({route}, {type(exc).__name__})."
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
