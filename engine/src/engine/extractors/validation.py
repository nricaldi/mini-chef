"""Validation rules determining recipe usability and review status."""

from engine.models import ItemStatus, RecipePayload


def is_usable_recipe(payload: RecipePayload) -> tuple[bool, list[str]]:
    """Return whether a recipe has the minimum required fields and any failure reasons."""
    reasons: list[str] = []
    if not payload.title.strip():
        reasons.append("title must not be empty")
    if not any(ingredient.item.strip() for ingredient in payload.ingredients):
        reasons.append("at least one non-empty ingredient is required")
    if not any(step.instruction.strip() for step in payload.steps):
        reasons.append("at least one non-empty step is required")
    return (len(reasons) == 0, reasons)


def compute_recipe_status(payload: RecipePayload) -> ItemStatus:
    """Compute initial item status after extraction."""
    usable, _ = is_usable_recipe(payload)
    if not usable:
        return "needs_review"
    if any(note.strip() for note in payload.missing_information):
        return "needs_review"
    if payload.confidence == "low":
        return "needs_review"
    return "ready"


def compute_edited_recipe_status(payload: RecipePayload) -> ItemStatus:
    """Compute item status after user edit without stripping informational notes."""
    usable, _ = is_usable_recipe(payload)
    return "ready" if usable else "needs_review"
