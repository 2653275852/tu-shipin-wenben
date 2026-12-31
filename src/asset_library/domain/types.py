from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class AuthContext:
    tenant_id: str
    project_id: str
    credential_id: str
    role: str

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


@dataclass(frozen=True, slots=True)
class RuntimeConfig:
    revision_id: int
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    bge_m3_api_base_url: str = "http://120.92.48.252:7059"
    bge_m3_timeout_s: float = 120.0
    bge_m3_max_length: int = 8192
    milvus_uri: str = "http://127.0.0.1:19530"
    milvus_token: str | None = None
    milvus_collection: str = "asset_vectors"
    dense_dimension: int = 1024
    vision_api_base_url: str = ""
    vision_api_key: str | None = None
    vision_model: str = ""
    vision_timeout_s: float = 120.0
    asr_api_base_url: str = ""
    asr_api_key: str | None = None
    asr_model: str = ""
    asr_timeout_s: float = 300.0
    audio_analysis_api_base_url: str = ""
    audio_analysis_api_key: str | None = None
    audio_analysis_model: str = ""
    audio_analysis_path: str = "/audio/analysis"
    audio_analysis_timeout_s: float = 300.0
    upload_root: str = "data/uploads"
    max_upload_bytes: int = 536870912
    max_video_duration_s: int = 21600
    worker_poll_interval_s: float = 1.0
    worker_lease_s: int = 120
    worker_heartbeat_s: int = 30
    max_attempts: int = 4
    retry_delays_s: tuple[int, ...] = (30, 120, 600)
    video_frame_interval_s: int = 5
    video_max_frames: int = 48
    video_max_frame_dimension: int = 1280
    parent_chunk_chars: int = 3600
    child_chunk_chars: int = 1200
    chunk_overlap_chars: int = 180


@dataclass(frozen=True, slots=True)
class ContentTargetInput:
    target_id: str
    asset_type: str
    target_type: str
    text: str
    order_index: int = 0
    start_ms: int | None = None
    end_ms: int | None = None
    parent_id: str | None = None
    child_id: str | None = None
    heading_path: str | None = None
    start_char: int | None = None
    end_char: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ProcessingResult:
    targets: list[ContentTargetInput]
    metadata: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class VectorHit:
    asset_id: str
    asset_type: str
    version_id: str
    target_id: str
    distance: float


@dataclass(frozen=True, slots=True)
class StoredFile:
    storage_key: str
    original_name: str
    content_type: str
    size_bytes: int
    sha256: str
    storage_root: str | None = None
