"""Deterministic mock Instagram Reel adapter for local development and tests."""

import asyncio
import uuid

from engine.adapters.base import (
    CanonicalSource,
    MediaFetchError,
    StageCallback,
    canonicalize_instagram_reel_url,
)
from engine.db import utc_now_iso
from engine.models import EvidenceRecord


class MockInstagramAdapter:
    """Fast deterministic adapter emitting realistic stage transitions and evidence."""

    platform = "instagram_reel"
    extraction_mode = "mock"

    def __init__(self, stage_delay_seconds: float = 0.0) -> None:
        self.stage_delay_seconds = stage_delay_seconds

    def canonicalize(self, url: str) -> CanonicalSource | None:
        return canonicalize_instagram_reel_url(url)

    async def extract_evidence(
        self,
        source: CanonicalSource,
        on_stage: StageCallback,
    ) -> EvidenceRecord:
        shortcode_lower = source.shortcode.lower()

        await on_stage("fetching_media")
        await asyncio.sleep(self.stage_delay_seconds)
        if "error" in shortcode_lower:
            raise MediaFetchError(
                f"Failed to download Instagram Reel '{source.shortcode}': media is unavailable or private."
            )

        await on_stage("transcribing")
        await asyncio.sleep(self.stage_delay_seconds)

        await on_stage("reading_frames")
        await asyncio.sleep(self.stage_delay_seconds)

        created_at = utc_now_iso()
        record_id = str(uuid.uuid4())
        thumb = f"https://cdn.example.com/mock/{source.shortcode}.jpg"

        if "unusable" in shortcode_lower:
            return EvidenceRecord(
                id=record_id,
                canonical_source_id=source.canonical_source_id,
                platform=self.platform,
                extraction_mode=self.extraction_mode,
                source_url=source.canonical_url,
                title="Weekend Cat Zoomies",
                description="Just my cat sprinting across the living room at 3am.",
                transcript="Look at him go! No cooking here, just pure chaos.",
                ocr_text="3AM ZOOMIES",
                thumbnail_url=thumb,
                created_at=created_at,
            )

        if "review" in shortcode_lower:
            return EvidenceRecord(
                id=record_id,
                canonical_source_id=source.canonical_source_id,
                platform=self.platform,
                extraction_mode=self.extraction_mode,
                source_url=source.canonical_url,
                title="Quick Spicy Chili Noodles",
                description="Easy chili oil noodles. Quantities were eyeballed in the clip.",
                transcript="Boil noodles until tender, toss with chili oil, soy sauce, and scallions.",
                ocr_text="Chili oil noodles - eyeball soy sauce",
                thumbnail_url=thumb,
                created_at=created_at,
            )

        return EvidenceRecord(
            id=record_id,
            canonical_source_id=source.canonical_source_id,
            platform=self.platform,
            extraction_mode=self.extraction_mode,
            source_url=source.canonical_url,
            title="Crispy Garlic Butter Pasta",
            description="Weeknight crispy garlic butter pasta with toasted parmesan breadcrumbs.",
            transcript=(
                "Boil spaghetti in salted water for 8 minutes. Meanwhile melt butter in a "
                "cast-iron skillet over medium heat, add finely minced garlic for 2 minutes, "
                "toss with pasta, lemon zest, and toasted breadcrumbs for 1 minute."
            ),
            ocr_text="8 oz spaghetti | 4 tbsp unsalted butter | 5 cloves garlic, finely minced | 1/2 cup parmesan",
            thumbnail_url=thumb,
            created_at=created_at,
        )
