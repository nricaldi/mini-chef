"""Extractor protocol and content usability error."""

from typing import Protocol

from engine.models import EvidenceRecord, RecipePayload, TargetType


class UnusableContentError(ValueError):
    """Raised when source evidence cannot yield a usable structured item."""


class Extractor(Protocol):
    target_type: TargetType

    async def extract(self, evidence: EvidenceRecord) -> RecipePayload: ...
