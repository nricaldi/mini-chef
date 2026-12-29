"""Single source of truth for engine domain and API Pydantic v2 schemas."""

from typing import Literal

from pydantic import BaseModel, Field

EvidenceSource = Literal["transcript", "onscreen_text", "description", "title"]
ConfidenceLevel = Literal["high", "medium", "low"]
ItemStatus = Literal["ready", "needs_review"]
TargetType = Literal["recipe"]
JobStatus = Literal["queued", "running", "succeeded", "failed"]
JobStage = Literal[
    "queued",
    "fetching_media",
    "transcribing",
    "reading_frames",
    "extracting",
    "done",
    "failed",
]


class Ingredient(BaseModel):
    item: str
    quantity: str | None = None
    unit: str | None = None
    preparation: str | None = None
    optional: bool = False
    source_evidence: list[EvidenceSource] = Field(default_factory=list)


class RecipeStep(BaseModel):
    step_number: int
    instruction: str
    time_seconds: int | None = None
    temperature_f: int | None = None
    tool: str | None = None
    source_evidence: list[EvidenceSource] = Field(default_factory=list)


class RecipePayload(BaseModel):
    title: str
    summary: str = ""
    ingredients: list[Ingredient] = Field(default_factory=list)
    steps: list[RecipeStep] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    confidence: ConfidenceLevel = "medium"


class EvidenceRecord(BaseModel):
    id: str
    canonical_source_id: str
    platform: str
    extraction_mode: str = "real"
    source_url: str
    title: str = ""
    description: str = ""
    transcript: str = ""
    ocr_text: str = ""
    thumbnail_url: str | None = None
    created_at: str


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


class AuthMeResponse(BaseModel):
    user: str


class IngestRequest(BaseModel):
    url: str
    target_type: TargetType = "recipe"
    note: str | None = None
    idempotency_key: str | None = None


class IngestResponse(BaseModel):
    job_id: str
    status: JobStatus
    stage: JobStage


class JobResponse(BaseModel):
    id: str
    source_url: str
    canonical_source_id: str | None = None
    target_type: TargetType
    status: JobStatus
    stage: JobStage
    item_id: str | None = None
    error_message: str | None = None
    created_by: str
    created_at: str
    updated_at: str


class JobsListResponse(BaseModel):
    jobs: list[JobResponse]


class ItemSummary(BaseModel):
    id: str
    type: TargetType
    title: str
    summary: str
    status: ItemStatus
    source_url: str
    thumbnail_url: str | None = None
    ingredient_count: int
    step_count: int
    tags: list[str] = Field(default_factory=list)
    created_by: str
    created_at: str
    updated_at: str


class ItemsListResponse(BaseModel):
    items: list[ItemSummary]


class ItemDetail(BaseModel):
    id: str
    type: TargetType
    title: str
    summary: str
    status: ItemStatus
    payload: RecipePayload
    source_url: str
    thumbnail_url: str | None = None
    created_by: str
    created_at: str
    updated_at: str


class ItemUpdateRequest(BaseModel):
    title: str | None = None
    summary: str | None = None
    payload: RecipePayload | None = None
