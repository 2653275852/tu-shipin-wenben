from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from asset_library.schemas.assets import AssetType


class IdentityView(BaseModel):
    tenant_id: str
    tenant_name: str
    project_id: str
    project_name: str
    credential_id: str
    role: str
    is_admin: bool


class JobSummary(BaseModel):
    job_id: str
    version_id: str
    version_no: int
    status: str
    current_stage: str
    progress: float
    attempt_count: int
    next_attempt_at: datetime | None
    error: dict[str, Any] | None
    operation_type: str
    created_at: datetime
    is_latest: bool


class JobItem(JobSummary):
    asset_id: str
    title: str | None
    type: AssetType
    active_version_id: str | None


class AssetListItem(BaseModel):
    asset_id: str
    type: AssetType
    title: str | None
    original_name: str
    size_bytes: int
    content_type: str
    status: str
    active_version_id: str | None
    created_at: datetime
    updated_at: datetime
    tag_ids: list[str] = Field(default_factory=list)
    latest_job: JobSummary | None = None


class AssetPage(BaseModel):
    items: list[AssetListItem]
    total: int
    page: int
    page_size: int


class JobPage(BaseModel):
    items: list[JobItem]
    total: int
    page: int
    page_size: int


class Overview(BaseModel):
    total_assets: int
    ready_assets: int
    processing_assets: int
    failed_assets: int
    total_bytes: int
    by_type: dict[str, int]
    recent_jobs: list[JobItem]


class AdminTagView(BaseModel):
    tag_id: str
    name: str
    parent_tag_id: str | None
    type: AssetType
    is_active: bool
    order_index: int


class VersionView(BaseModel):
    version_id: str
    version_no: int
    status: str
    is_active: bool
    created_at: datetime
