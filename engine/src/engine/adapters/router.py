"""URL router dispatching source URLs to registered adapters."""

from collections.abc import Sequence

from engine.adapters.base import (
    CanonicalSource,
    MediaFetchError,
    SourceAdapter,
    StageCallback,
    UnsupportedURLError,
    canonicalize_instagram_reel_url,
)
from engine.adapters.mock import MockInstagramAdapter
from engine.config import Settings
from engine.models import EvidenceRecord


class _UnconfiguredInstagramAdapter:
    """Placeholder adapter used when MOCK_EXTRACTION=0 and no real adapter is installed."""

    platform = "instagram_reel"
    extraction_mode = "real"

    def canonicalize(self, url: str) -> CanonicalSource | None:
        return canonicalize_instagram_reel_url(url)

    async def extract_evidence(
        self,
        source: CanonicalSource,
        on_stage: StageCallback,
    ) -> EvidenceRecord:
        raise MediaFetchError(
            "Real InstagramReelAdapter is not installed. "
            "Set MOCK_ADAPTER=1 (or MOCK_EXTRACTION=1) or install engine.adapters.instagram."
        )


class AdapterRouter:
    """Resolve an input URL to its canonical source descriptor and adapter."""

    def __init__(self, adapters: Sequence[SourceAdapter]) -> None:
        self._adapters = list(adapters)

    def resolve(self, url: str) -> tuple[CanonicalSource, SourceAdapter]:
        for adapter in self._adapters:
            canonical = adapter.canonicalize(url)
            if canonical is not None:
                return canonical, adapter
        raise UnsupportedURLError(
            "Unsupported URL. Only Instagram Reel URLs are supported."
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> "AdapterRouter":
        if settings.use_mock_adapter:
            return cls([MockInstagramAdapter()])
        try:
            from engine.adapters.instagram import InstagramReelAdapter  # type: ignore[import-not-found]
        except ImportError:
            return cls([_UnconfiguredInstagramAdapter()])
        return cls([InstagramReelAdapter(settings)])
