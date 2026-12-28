"""Deterministic mock recipe extractor for local development and tests."""

from engine.extractors.base import UnusableContentError
from engine.models import EvidenceRecord, Ingredient, RecipePayload, RecipeStep, TargetType


class MockRecipeExtractor:
    """Convert mock evidence records into deterministic RecipePayload fixtures."""

    target_type: TargetType = "recipe"

    async def extract(self, evidence: EvidenceRecord) -> RecipePayload:
        source_hint = evidence.canonical_source_id.lower()

        if "unusable" in source_hint:
            raise UnusableContentError(
                "Source content does not contain a usable recipe (no ingredients or cooking steps detected)."
            )

        if "review" in source_hint:
            return RecipePayload(
                title="Quick Spicy Chili Noodles",
                summary="Fast pantry chili oil noodles with missing exact quantities.",
                ingredients=[
                    Ingredient(
                        item="noodles",
                        quantity=None,
                        unit=None,
                        source_evidence=["transcript", "onscreen_text"],
                    ),
                    Ingredient(
                        item="chili oil",
                        quantity=None,
                        unit=None,
                        source_evidence=["transcript", "onscreen_text"],
                    ),
                    Ingredient(
                        item="soy sauce",
                        quantity=None,
                        unit=None,
                        source_evidence=["transcript"],
                    ),
                    Ingredient(
                        item="scallions",
                        quantity=None,
                        unit=None,
                        preparation="sliced",
                        optional=True,
                        source_evidence=["transcript"],
                    ),
                ],
                steps=[
                    RecipeStep(
                        step_number=1,
                        instruction="Boil noodles until tender and drain well.",
                        time_seconds=240,
                        tool="saucepan",
                        source_evidence=["transcript"],
                    ),
                    RecipeStep(
                        step_number=2,
                        instruction="Toss hot noodles with chili oil, soy sauce, and scallions.",
                        source_evidence=["transcript", "onscreen_text"],
                    ),
                ],
                tools=["saucepan", "mixing bowl"],
                tags=["noodles", "spicy", "quick"],
                missing_information=[
                    "Exact noodle weight was not stated.",
                    "Soy sauce and chili oil amounts were eyeballed.",
                ],
                confidence="low",
            )

        return RecipePayload(
            title="Crispy Garlic Butter Pasta",
            summary="Weeknight spaghetti tossed in browned garlic butter, lemon zest, and toasted parmesan breadcrumbs.",
            ingredients=[
                Ingredient(
                    item="spaghetti",
                    quantity="8",
                    unit="oz",
                    source_evidence=["onscreen_text", "transcript"],
                ),
                Ingredient(
                    item="unsalted butter",
                    quantity="4",
                    unit="tbsp",
                    source_evidence=["onscreen_text", "transcript"],
                ),
                Ingredient(
                    item="garlic",
                    quantity="5",
                    unit="cloves",
                    preparation="finely minced",
                    source_evidence=["onscreen_text", "transcript"],
                ),
                Ingredient(
                    item="parmesan",
                    quantity="1/2",
                    unit="cup",
                    preparation="grated",
                    source_evidence=["onscreen_text"],
                ),
                Ingredient(
                    item="lemon zest",
                    quantity="1",
                    unit="tsp",
                    optional=True,
                    source_evidence=["transcript"],
                ),
            ],
            steps=[
                RecipeStep(
                    step_number=1,
                    instruction="Boil spaghetti in generously salted water until al dente.",
                    time_seconds=480,
                    tool="large pot",
                    source_evidence=["transcript"],
                ),
                RecipeStep(
                    step_number=2,
                    instruction="Melt butter in a cast-iron skillet over medium heat and cook finely minced garlic until golden and fragrant.",
                    time_seconds=120,
                    temperature_f=325,
                    tool="cast-iron skillet",
                    source_evidence=["transcript", "onscreen_text"],
                ),
                RecipeStep(
                    step_number=3,
                    instruction="Toss pasta with garlic butter, parmesan, lemon zest, and toasted breadcrumbs until glossy.",
                    time_seconds=60,
                    tool="cast-iron skillet",
                    source_evidence=["transcript", "description"],
                ),
            ],
            tools=["large pot", "cast-iron skillet"],
            tags=["pasta", "weeknight", "quick", "italian"],
            missing_information=[],
            confidence="high",
        )
