"""Registry mapping target types to extractor implementations."""

from collections.abc import Sequence

from engine.config import Settings
from engine.extractors.base import Extractor
from engine.extractors.mock_recipe import MockRecipeExtractor
from engine.models import EvidenceRecord, RecipePayload, TargetType


class _UnconfiguredRecipeExtractor:
    """Placeholder extractor used when MOCK_EXTRACTION=0 and no real extractor is installed."""

    target_type: TargetType = "recipe"

    async def extract(self, evidence: EvidenceRecord) -> RecipePayload:
        raise RuntimeError(
            "Real RecipeExtractor is not installed. "
            "Set MOCK_EXTRACTOR=1 (or MOCK_EXTRACTION=1) or install engine.extractors.recipe."
        )


class ExtractorRegistry:
    """Resolve an extractor by target type."""

    def __init__(self, extractors: Sequence[Extractor]) -> None:
        self._extractors: dict[TargetType, Extractor] = {
            extractor.target_type: extractor for extractor in extractors
        }

    def get(self, target_type: TargetType) -> Extractor:
        extractor = self._extractors.get(target_type)
        if extractor is None:
            raise KeyError(f"No extractor registered for target type '{target_type}'")
        return extractor

    @classmethod
    def from_settings(cls, settings: Settings) -> "ExtractorRegistry":
        if settings.use_mock_extractor:
            return cls([MockRecipeExtractor()])
        try:
            from engine.extractors.recipe import RecipeExtractor  # type: ignore[import-not-found]
        except ImportError:
            return cls([_UnconfiguredRecipeExtractor()])
        return cls([RecipeExtractor(settings)])
