"""LLM-backed structured recipe extractor with conservative prompts and validation retry."""

from copy import deepcopy
import json
from typing import Any

from pydantic import ValidationError

from engine.config import Settings
from engine.extractors.base import UnusableContentError
from engine.extractors.validation import is_usable_recipe
from engine.llm import LLMResponseError, StructuredLLMClient
from engine.models import EvidenceRecord, RecipePayload, TargetType

_SCHEMA_NAME = "recipe_payload"
_MAX_ATTEMPTS = 2
_MAX_PREVIOUS_OUTPUT_CHARS = 8000
_MAX_VALIDATION_ERRORS = 5

_SOURCE_EVIDENCE_ALIASES: dict[str, str] = {
    "transcript": "transcript",
    "audio": "transcript",
    "speech": "transcript",
    "narration": "transcript",
    "voiceover": "transcript",
    "spoken": "transcript",
    "video_transcription": "transcript",
    "transcription": "transcript",
    "onscreen_text": "onscreen_text",
    "on_screen_text": "onscreen_text",
    "onscreen": "onscreen_text",
    "ocr": "onscreen_text",
    "ocr_text": "onscreen_text",
    "video_ocr": "onscreen_text",
    "video_text": "onscreen_text",
    "screen_text": "onscreen_text",
    "text_overlay": "onscreen_text",
    "overlay": "onscreen_text",
    "description": "description",
    "caption": "description",
    "video_description": "description",
    "post_description": "description",
    "post_caption": "description",
    "title": "title",
    "video_title": "title",
}

_SYSTEM_PROMPT = """You extract structured recipes from imperfect multimodal video evidence.

Rules:
- Use ONLY the provided evidence (title, description, transcript, ocr_text).
- Prefer title and description for the dish name and tags when clear.
- When multiple sources provide a fact, prefer the more specific value; if two sources explicitly conflict, note the conflict in missing_information.
- Never invent or guess ingredient quantities, units, preparation notes, cook times (time_seconds), or temperatures (temperature_f). Use null for missing values and record important gaps in missing_information.
- If the evidence is NOT a recipe, or lacks concrete ingredients and cooking steps, do NOT hallucinate a recipe: return ingredients: [], steps: [], confidence: "low", and explain why in missing_information.
- Restrict every source_evidence entry to: "transcript", "onscreen_text", "description", "title".
- Number steps sequentially starting at 1.
- Set confidence to "high" only when ingredients, quantities, and steps are clear and complete; "medium" when usable with minor gaps; "low" when key details are missing, ambiguous, or the content is not a recipe.
- Return ONLY valid JSON matching the requested schema."""


def _has_usable_evidence(evidence: EvidenceRecord) -> bool:
    return any(
        field.strip()
        for field in (
            evidence.title,
            evidence.description,
            evidence.transcript,
            evidence.ocr_text,
        )
    )


def _build_evidence_prompt(evidence: EvidenceRecord) -> str:
    def _value(text: str) -> str:
        stripped = text.strip()
        return stripped if stripped else "(none)"

    return (
        "Extract a structured recipe from the following video evidence:\n\n"
        f"title: {_value(evidence.title)}\n"
        f"description: {_value(evidence.description)}\n"
        f"transcript: {_value(evidence.transcript)}\n"
        f"ocr_text: {_value(evidence.ocr_text)}"
    )


def _normalize_source_evidence(value: Any) -> Any:
    if value is None:
        return []
    raw_items: list[Any]
    if isinstance(value, str):
        raw_items = [value]
    elif isinstance(value, list):
        raw_items = value
    else:
        return value

    normalized: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        if not isinstance(item, str):
            continue
        key = item.strip().lower().replace("-", "_").replace(" ", "_")
        mapped = _SOURCE_EVIDENCE_ALIASES.get(key)
        if mapped is not None and mapped not in seen:
            seen.add(mapped)
            normalized.append(mapped)
    return normalized


def _normalize_optional_str(value: Any) -> Any:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped if stripped else None
    return value


def _normalize_string_list(value: Any) -> Any:
    if not isinstance(value, list):
        return value
    cleaned: list[Any] = []
    for item in value:
        if isinstance(item, str):
            stripped = item.strip()
            if stripped:
                cleaned.append(stripped)
        else:
            cleaned.append(item)
    return cleaned


def _normalize_raw_payload(raw: dict[str, Any]) -> dict[str, Any]:
    """Defensively normalize benign LLM formatting quirks without fabricating cooking facts."""
    data = deepcopy(raw)

    if isinstance(data.get("title"), str):
        data["title"] = data["title"].strip()
    if isinstance(data.get("summary"), str):
        data["summary"] = data["summary"].strip()
    if isinstance(data.get("confidence"), str):
        data["confidence"] = data["confidence"].strip().lower()

    for list_field in ("tools", "tags", "missing_information"):
        if list_field in data:
            data[list_field] = _normalize_string_list(data[list_field])

    ingredients = data.get("ingredients")
    if isinstance(ingredients, list):
        normalized_ingredients: list[Any] = []
        for entry in ingredients:
            if not isinstance(entry, dict):
                normalized_ingredients.append(entry)
                continue
            item = entry.get("item")
            if isinstance(item, str):
                entry["item"] = item.strip()
                if not entry["item"]:
                    continue
            quantity = entry.get("quantity")
            if isinstance(quantity, (int, float)) and not isinstance(quantity, bool):
                entry["quantity"] = str(quantity)
            else:
                entry["quantity"] = _normalize_optional_str(quantity)
            entry["unit"] = _normalize_optional_str(entry.get("unit"))
            entry["preparation"] = _normalize_optional_str(entry.get("preparation"))
            if "source_evidence" in entry:
                entry["source_evidence"] = _normalize_source_evidence(
                    entry["source_evidence"]
                )
            normalized_ingredients.append(entry)
        data["ingredients"] = normalized_ingredients

    steps = data.get("steps")
    if isinstance(steps, list):
        normalized_steps: list[Any] = []
        all_dicts = all(isinstance(step, dict) for step in steps)
        for step in steps:
            if not isinstance(step, dict):
                normalized_steps.append(step)
                continue
            instruction = step.get("instruction")
            if isinstance(instruction, str):
                step["instruction"] = instruction.strip()
            step["tool"] = _normalize_optional_str(step.get("tool"))
            if "source_evidence" in step:
                step["source_evidence"] = _normalize_source_evidence(
                    step["source_evidence"]
                )
            normalized_steps.append(step)

        if all_dicts:
            non_empty_steps = [
                step
                for step in normalized_steps
                if not isinstance(step.get("instruction"), str)
                or step["instruction"] != ""
            ]
            has_valid_instruction = any(
                isinstance(step.get("instruction"), str) and step["instruction"] != ""
                for step in non_empty_steps
            )
            if has_valid_instruction:
                for index, step in enumerate(non_empty_steps, start=1):
                    step["step_number"] = index
                normalized_steps = non_empty_steps

        data["steps"] = normalized_steps

    return data


def _format_validation_error(exc: ValidationError) -> str:
    errors = exc.errors()
    parts: list[str] = []
    for err in errors[:_MAX_VALIDATION_ERRORS]:
        loc = ".".join(str(segment) for segment in err.get("loc", ())) or "<root>"
        msg = err.get("msg", "invalid value")
        parts.append(f"{loc}: {msg}")
    if len(errors) > _MAX_VALIDATION_ERRORS:
        parts.append(f"(+{len(errors) - _MAX_VALIDATION_ERRORS} more)")
    return "; ".join(parts)


def _build_recipe_json_schema() -> dict[str, Any]:
    schema = RecipePayload.model_json_schema()
    required = list(schema.get("required", []))
    for field in ("title", "ingredients", "steps"):
        if field not in required:
            required.append(field)
    schema["required"] = required
    return schema


def _parse_and_validate_payload(raw_text: str) -> tuple[RecipePayload | None, str | None]:
    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        return None, f"Invalid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})"

    if not isinstance(parsed, dict):
        return None, f"Expected a JSON object at top level, got {type(parsed).__name__}."

    missing_required = [field for field in ("ingredients", "steps") if field not in parsed]
    if missing_required:
        return None, f"Missing required field(s): {', '.join(missing_required)}"

    normalized = _normalize_raw_payload(parsed)
    try:
        return RecipePayload.model_validate(normalized), None
    except ValidationError as exc:
        return None, _format_validation_error(exc)


class RecipeExtractor:
    """Extract a validated RecipePayload from EvidenceRecord via StructuredLLMClient."""

    target_type: TargetType = "recipe"

    def __init__(
        self,
        settings: Settings,
        *,
        llm_client: StructuredLLMClient | None = None,
    ) -> None:
        self._settings = settings
        self._llm_client = llm_client or StructuredLLMClient.from_settings(settings)
        self._json_schema = _build_recipe_json_schema()

    @property
    def llm_client(self) -> StructuredLLMClient:
        return self._llm_client

    async def extract(self, evidence: EvidenceRecord) -> RecipePayload:
        if not _has_usable_evidence(evidence):
            raise UnusableContentError(
                "Source evidence contains no usable text across title, description, transcript, and ocr_text."
            )

        messages: list[dict[str, str]] = [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": _build_evidence_prompt(evidence)},
        ]

        last_error = "Unknown validation error."
        payload: RecipePayload | None = None

        for attempt in range(1, _MAX_ATTEMPTS + 1):
            raw_output = await self._llm_client.complete_json(
                messages,
                json_schema=self._json_schema,
                schema_name=_SCHEMA_NAME,
            )
            payload, error_message = _parse_and_validate_payload(raw_output)
            if payload is not None:
                break

            last_error = error_message or last_error
            if attempt >= _MAX_ATTEMPTS:
                raise LLMResponseError(
                    f"LLM output failed recipe schema validation after {_MAX_ATTEMPTS} attempts: {last_error}"
                )

            truncated_output = raw_output[:_MAX_PREVIOUS_OUTPUT_CHARS]
            messages = [
                *messages,
                {"role": "assistant", "content": truncated_output},
                {
                    "role": "user",
                    "content": (
                        "Your previous JSON output could not be validated against the recipe schema.\n"
                        f"Validation error: {last_error}\n"
                        "Return ONLY repaired valid JSON matching the schema. "
                        "Do not invent any facts not present in the original evidence."
                    ),
                },
            ]

        assert payload is not None
        usable, reasons = is_usable_recipe(payload)
        if not usable:
            notes = [note.strip() for note in payload.missing_information if note.strip()]
            detail = "; ".join(reasons)
            if notes:
                detail = f"{detail}. Notes: {'; '.join(notes)}"
            raise UnusableContentError(
                f"Source content does not contain a usable recipe ({detail})."
            )

        return payload
