"""Source adapter package exports."""

from engine.adapters.base import (
    CanonicalSource,
    MediaFetchError,
    SourceAdapter,
    StageCallback,
    UnsupportedURLError,
    canonicalize_instagram_reel_url,
)
from engine.adapters.mock import MockInstagramAdapter
from engine.adapters.router import AdapterRouter

__all__ = [
    "AdapterRouter",
    "CanonicalSource",
    "MediaFetchError",
    "MockInstagramAdapter",
    "SourceAdapter",
    "StageCallback",
    "UnsupportedURLError",
    "canonicalize_instagram_reel_url",
]
