"""Unit tests for recipe usability and needs_review status boundaries."""

from engine.extractors.validation import (
    compute_edited_recipe_status,
    compute_recipe_status,
    is_usable_recipe,
)
from engine.models import Ingredient, RecipePayload, RecipeStep


def _valid_payload(**overrides: object) -> RecipePayload:
    defaults: dict[str, object] = {
        "title": "Tomato Soup",
        "summary": "Simple roasted tomato soup.",
        "ingredients": [Ingredient(item="tomatoes")],
        "steps": [RecipeStep(step_number=1, instruction="Roast and blend.")],
        "missing_information": [],
        "confidence": "high",
    }
    defaults.update(overrides)
    return RecipePayload(**defaults)


def test_usable_recipe_passes() -> None:
    usable, reasons = is_usable_recipe(_valid_payload())
    assert usable is True
    assert reasons == []


def test_empty_or_whitespace_title_is_unusable() -> None:
    for bad_title in ("", "   \t\n"):
        usable, reasons = is_usable_recipe(_valid_payload(title=bad_title))
        assert usable is False
        assert any("title" in reason for reason in reasons)


def test_empty_or_whitespace_ingredients_is_unusable() -> None:
    for bad_ingredients in ([], [Ingredient(item="   ")]):
        usable, reasons = is_usable_recipe(_valid_payload(ingredients=bad_ingredients))
        assert usable is False
        assert any("ingredient" in reason for reason in reasons)


def test_empty_or_whitespace_steps_is_unusable() -> None:
    for bad_steps in ([], [RecipeStep(step_number=1, instruction="   ")]):
        usable, reasons = is_usable_recipe(_valid_payload(steps=bad_steps))
        assert usable is False
        assert any("step" in reason for reason in reasons)


def test_multiple_missing_fields_all_reported() -> None:
    usable, reasons = is_usable_recipe(
        RecipePayload(title="  ", ingredients=[], steps=[])
    )
    assert usable is False
    assert len(reasons) == 3


def test_compute_recipe_status_boundaries() -> None:
    assert compute_recipe_status(_valid_payload(confidence="high")) == "ready"
    assert compute_recipe_status(_valid_payload(confidence="medium")) == "ready"
    assert compute_recipe_status(_valid_payload(missing_information=["  "])) == "ready"
    assert (
        compute_recipe_status(
            _valid_payload(missing_information=["Exact salt amount missing"])
        )
        == "needs_review"
    )
    assert compute_recipe_status(_valid_payload(confidence="low")) == "needs_review"
    assert compute_recipe_status(_valid_payload(title="")) == "needs_review"


def test_compute_edited_recipe_status_clears_needs_review_and_preserves_notes() -> None:
    notes = ["Oven temperature not specified."]
    edited = _valid_payload(missing_information=list(notes), confidence="low")
    assert compute_edited_recipe_status(edited) == "ready"
    assert edited.missing_information == notes

    still_incomplete = _valid_payload(ingredients=[], missing_information=list(notes))
    assert compute_edited_recipe_status(still_incomplete) == "needs_review"
