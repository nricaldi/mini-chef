"""Source adapter abstractions and Instagram Reel URL canonicalization."""

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlsplit

from engine.models import EvidenceRecord, JobStage

StageCallback = Callable[[JobStage], Awaitable[None]]

_INSTAGRAM_HOSTS = frozenset({"instagram.com", "www.instagram.com", "m.instagram.com"})
_RESERVED_FIRST_SEGMENTS = frozenset({"reel", "reels", "p", "tv", "stories"})
_USERNAME_RE = re.compile(r"^[A-Za-z0-9._]+$")
_SHORTCODE_RE = re.compile(r"^[A-Za-z0-9_-]{2,128}$")


class UnsupportedURLError(ValueError):
    """Raised when no registered adapter accepts the provided URL."""


class MediaFetchError(RuntimeError):
    """Raised when an adapter fails to acquire or process media evidence."""


@dataclass(frozen=True)
class CanonicalSource:
    canonical_source_id: str
    platform: str
    canonical_url: str
    shortcode: str


class SourceAdapter(Protocol):
    platform: str
    extraction_mode: str

    def canonicalize(self, url: str) -> CanonicalSource | None: ...

    async def extract_evidence(
        self,
        source: CanonicalSource,
        on_stage: StageCallback,
    ) -> EvidenceRecord: ...


def canonicalize_instagram_reel_url(url: str) -> CanonicalSource | None:
    """Validate and canonicalize supported Instagram Reel URLs.

    Accepts:
    - instagram.com/reel/<shortcode>
    - www.instagram.com/reels/<shortcode>
    - m.instagram.com/reel/<shortcode>
    - instagram.com/<username>/reel/<shortcode>
    - instagram.com/<username>/reels/<shortcode>
    """
    cleaned = url.strip()
    if not cleaned:
        return None
    try:
        parsed = urlsplit(cleaned)
        hostname = (parsed.hostname or "").lower()
        _ = parsed.port
    except ValueError:
        return None
    if parsed.scheme.lower() not in {"http", "https"}:
        return None
    if hostname not in _INSTAGRAM_HOSTS:
        return None

    segments = [segment for segment in parsed.path.split("/") if segment]
    shortcode: str | None = None
    if len(segments) == 2 and segments[0].lower() in {"reel", "reels"}:
        shortcode = segments[1]
    elif (
        len(segments) == 3
        and segments[1].lower() in {"reel", "reels"}
        and segments[0].lower() not in _RESERVED_FIRST_SEGMENTS
        and _USERNAME_RE.fullmatch(segments[0])
    ):
        shortcode = segments[2]

    if not shortcode or not _SHORTCODE_RE.fullmatch(shortcode):
        return None

    return CanonicalSource(
        canonical_source_id=f"ig_reel:{shortcode}",
        platform="instagram_reel",
        canonical_url=f"https://www.instagram.com/reel/{shortcode}/",
        shortcode=shortcode,
    )
