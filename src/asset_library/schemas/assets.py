from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

AssetType = Literal["video", "image", "audio", "text"]


class AssetAccepted(BaseModel):
    asset_id: str
    version_id: str
    job_id: str
    status: Literal["processing", "ready", "failed"]


class AssetStatus(BaseModel):
    asset_id: str
    type: AssetType
    status: Literal["processing", "ready", "failed"]
    current_stage: str | None = None
    progress: float = 0.0
    version: str | None = None
    error: dict[str, Any] | None = None
    retryable: bool = False


class AssetMetadataPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=500)
    tag_ids: list[str] | None = None
    ratio_mode: Literal["auto", "manual"] | None = None
    ratio_class: str | None = None
    audio_kind: Literal["other", "clone"] | None = None
    voice_gender: Literal["male", "female"] | None = None
    authorization_ref: str | None = None
    fields: dict[str, Any] = Field(default_factory=dict)


class AssetRevisionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str | None = None
    description: str | None = None
    ocr_text: str | None = None
    transcript_segments: list[dict[str, Any]] | None = None
    video_segments: list[dict[str, Any]] | None = None
    parent_chunks: list[dict[str, Any]] | None = None
    child_chunks: list[dict[str, Any]] | None = None
    target_updates: dict[str, str] = Field(default_factory=dict)
    replacement_targets: list[dict[str, Any]] | None = None
    fields: dict[str, Any] = Field(default_factory=dict)


class AssetDetail(BaseModel):
    asset_id: str
    type: AssetType
    title: str | None = None
    tag_ids: list[str] = Field(default_factory=list)
    status: Literal["processing", "ready", "failed"]
    version: str | None = None
    content: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class DownloadUrlResponse(BaseModel):
    url: str
    expires_at: str


class TagView(BaseModel):
    tag_id: str
    name: str
    parent_tag_id: str | None = None


class TagCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    type: AssetType
    parent_tag_id: str | None = None
    order_index: int = 0


class TagPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    is_active: bool | None = None
    order_index: int | None = None


class TagMoveRequest(BaseModel):
    asset_ids: list[str] = Field(min_length=1)
    source_tag_id: str
    target_tag_id: str


class TagMoveResponse(BaseModel):
    moved: int


class SearchFilters(BaseModel):
    type: AssetType | None = None
    tag_ids: list[str] = Field(default_factory=list)
    ratio_class: str | None = None
    actual_ratio_class: str | None = None
    audio_kind: Literal["other", "clone"] | None = None
    voice_gender: Literal["male", "female"] | None = None
    person_names: list[str] = Field(default_factory=list)
    locations: list[str] = Field(default_factory=list)


class SearchRequest(BaseModel):
    query: str | None = Field(default=None, max_length=32000)
    filters: SearchFilters = Field(default_factory=SearchFilters)
    limit: int = Field(default=10, ge=1, le=100)

    @model_validator(mode="after")
    def require_query_or_filters(self) -> SearchRequest:
        if not (self.query and self.query.strip()) and not any(
            [
                self.filters.type,
                self.filters.tag_ids,
                self.filters.ratio_class,
                self.filters.actual_ratio_class,
                self.filters.audio_kind,
                self.filters.voice_gender,
                self.filters.person_names,
                self.filters.locations,
            ]
        ):
            raise ValueError("query or at least one filter is required")
        return self


class SearchItem(BaseModel):
    asset_id: str
    type: AssetType
    title: str | None = None
    version: str | None = None
    tag_ids: list[str] = Field(default_factory=list)
    score: float | None = None
    target_type: str | None = None
    excerpt: str | None = None
    start_ms: int | None = None
    end_ms: int | None = None
    parent_id: str | None = None
    child_id: str | None = None
    heading_path: str | None = None
    start_char: int | None = None
    end_char: int | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class SearchResponse(BaseModel):
    items: list[SearchItem]
