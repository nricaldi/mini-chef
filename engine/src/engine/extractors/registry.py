"""Registry mapping target types to extractor implementations."""

from collections.abc import Sequence

from engine.config import Settings
from engine.extractors.base import Extractor
from engine.extractors.mock_recipe import MockRecipeExtractor
from engine.extractors.recipe import RecipeExtractor
from engine.llm import build_llm_provider
from engine.models import TargetType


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
        return cls([RecipeExtractor(build_llm_provider(settings))])
