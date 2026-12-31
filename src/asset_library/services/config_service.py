from __future__ import annotations

import math
import re
from dataclasses import asdict, fields
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from asset_library.core.security import decrypt_secret, encrypt_secret
from asset_library.db.models import Asset, ConfigAuditLog, SystemConfig, SystemConfigRevision
from asset_library.domain.types import AuthContext, RuntimeConfig
from asset_library.schemas.config import ConfigPatch, ConfigView

SECRET_KEYS = {
    "milvus_token",
    "vision_api_key",
    "asr_api_key",
    "audio_analysis_api_key",
}
CONFIG_FIELDS = {item.name for item in fields(RuntimeConfig)} - {"revision_id"}
DEFAULTS = asdict(RuntimeConfig(revision_id=0))
DEFAULTS.pop("revision_id", None)


def _active_revision(session: Session) -> SystemConfigRevision | None:
    return session.scalar(
        select(SystemConfigRevision)
        .where(SystemConfigRevision.is_active.is_(True))
        .order_by(SystemConfigRevision.id.desc())
    )


def _decode_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    values = dict(DEFAULTS)
    for key, value in snapshot.items():
        if key not in CONFIG_FIELDS:
            continue
        if key in SECRET_KEYS and isinstance(value, str) and value.startswith("aesgcm:"):
            values[key] = decrypt_secret(value)
        else:
            values[key] = value
    if isinstance(values.get("retry_delays_s"), list):
        values["retry_delays_s"] = tuple(values["retry_delays_s"])
    return values


def get_active_config(session: Session) -> RuntimeConfig:
    revision = _active_revision(session)
    if revision is None:
        return RuntimeConfig(revision_id=0)
    values = _decode_snapshot(revision.config_json or {})
    return RuntimeConfig(revision_id=revision.id, **values)


def get_config_for_revision(session: Session, revision_id: int | None) -> RuntimeConfig:
    if revision_id is None or revision_id == 0:
        return get_active_config(session)
    revision = session.get(SystemConfigRevision, revision_id)
    if revision is None:
        raise LookupError(f"configuration revision {revision_id} not found")
    values = _decode_snapshot(revision.config_json or {})
    return RuntimeConfig(revision_id=revision.id, **values)


def snapshot_for_job(session: Session) -> int:
    revision = _active_revision(session)
    return revision.id if revision else 0


def _configured_flags(snapshot: dict[str, Any]) -> dict[str, bool]:
    return {key: bool(snapshot.get(key)) for key in sorted(SECRET_KEYS)}


def get_config_view(session: Session) -> ConfigView:
    revision = _active_revision(session)
    snapshot = dict(revision.config_json or {}) if revision else dict(DEFAULTS)
    safe_values = {
        key: value for key, value in _decode_snapshot(snapshot).items() if key not in SECRET_KEYS
    }
    return ConfigView(
        revision_id=revision.id if revision else 0,
        values=safe_values,
        secret_configured=_configured_flags(snapshot),
    )


def _validate_setting(key: str, value: Any) -> Any:
    if key not in CONFIG_FIELDS:
        raise ValueError(f"unknown configuration key: {key}")
    if key in SECRET_KEYS:
        if value is None or value == "":
            return None
        if not isinstance(value, str):
            raise ValueError(f"{key} must be a string")
        return encrypt_secret(value)

    default = DEFAULTS[key]
    if isinstance(default, bool):
        if not isinstance(value, bool):
            raise ValueError(f"{key} must be a boolean")
    elif isinstance(default, int):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{key} must be an integer")
    elif isinstance(default, float):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{key} must be numeric")
        value = float(value)
    elif isinstance(default, str):
        if not isinstance(value, str):
            raise ValueError(f"{key} must be a string")
    elif isinstance(default, tuple):
        if not isinstance(value, (list, tuple)) or not all(type(x) is int for x in value):
            raise ValueError(f"{key} must be an integer array")
        value = list(value)

    if key.endswith("_port") and not 1 <= value <= 65535:
        raise ValueError(f"{key} must be between 1 and 65535")
    if key.endswith("_url") or key == "milvus_uri":
        if value or key in {"bge_m3_api_base_url", "milvus_uri"}:
            parsed = urlsplit(value)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                raise ValueError(f"{key} must be an absolute HTTP or HTTPS URL")
            if parsed.username or parsed.password or parsed.query or parsed.fragment:
                raise ValueError(f"{key} must not contain credentials, a query, or a fragment")
            try:
                parsed.port
            except ValueError as exc:
                raise ValueError(f"{key} has an invalid port") from exc
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{key} must be finite")
    if key.endswith("_s") and isinstance(value, (int, float)) and value <= 0:
        raise ValueError(f"{key} must be greater than zero")
    if (
        key
        in {
            "dense_dimension",
            "max_attempts",
            "video_max_frames",
            "video_frame_interval_s",
            "max_upload_bytes",
            "video_max_frame_dimension",
        }
        and value <= 0
    ):
        raise ValueError(f"{key} must be greater than zero")
    if key in {"parent_chunk_chars", "child_chunk_chars"} and value < 100:
        raise ValueError(f"{key} must be at least 100")
    if key == "chunk_overlap_chars" and value < 0:
        raise ValueError("chunk_overlap_chars must not be negative")
    if key == "retry_delays_s" and (not value or any(delay <= 0 for delay in value)):
        raise ValueError("retry_delays_s must contain positive integers")
    if key == "bge_m3_max_length" and not 1 <= value <= 8192:
        raise ValueError("bge_m3_max_length must be between 1 and 8192")
    if key == "milvus_collection" and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,254}", value):
        raise ValueError("milvus_collection must be a valid Milvus collection name")
    if key in {"api_host", "upload_root"} and not value.strip():
        raise ValueError(f"{key} cannot be blank")
    if key == "audio_analysis_path":
        parsed = urlsplit(value)
        if (
            not value
            or parsed.scheme
            or parsed.netloc
            or parsed.query
            or parsed.fragment
            or ".." in value.split("/")
        ):
            raise ValueError("audio_analysis_path must be an endpoint path")
    return value


def update_config(session: Session, actor: AuthContext, changes: ConfigPatch) -> ConfigView:
    if not actor.is_admin:
        raise PermissionError("admin credential required")

    current_revision = _active_revision(session)
    snapshot = dict(current_revision.config_json or {}) if current_revision else dict(DEFAULTS)
    normalized_changes: dict[str, Any] = {}
    for key, value in changes.values.items():
        validated = _validate_setting(key, value)
        normalized_changes[key] = validated
        snapshot[key] = validated

    # Validate the effective non-secret settings together before recording a revision.
    effective_values = _decode_snapshot(snapshot)
    effective = RuntimeConfig(revision_id=0, **effective_values)
    if effective.worker_heartbeat_s >= effective.worker_lease_s:
        raise ValueError("worker_heartbeat_s must be smaller than worker_lease_s")
    if effective.child_chunk_chars > effective.parent_chunk_chars:
        raise ValueError("child_chunk_chars must not exceed parent_chunk_chars")
    if effective.chunk_overlap_chars >= effective.child_chunk_chars:
        raise ValueError("chunk_overlap_chars must be smaller than child_chunk_chars")
    previous = (
        _decode_snapshot(current_revision.config_json or {}) if current_revision else DEFAULTS
    )
    index_keys = {
        "dense_dimension",
        "milvus_uri",
        "milvus_collection",
        "bge_m3_api_base_url",
        "bge_m3_max_length",
    }
    if any(previous[key] != effective_values[key] for key in index_keys):
        if session.scalar(select(Asset.id).limit(1)) is not None:
            raise ValueError(
                "existing assets require a vector migration before changing the embedding or Milvus index configuration"
            )

    if current_revision:
        changed = session.execute(
            update(SystemConfigRevision)
            .where(
                SystemConfigRevision.id == current_revision.id,
                SystemConfigRevision.is_active.is_(True),
            )
            .values(is_active=False)
        )
        if changed.rowcount != 1:
            session.rollback()
            raise ValueError("configuration changed concurrently, reload and submit again")

    revision = SystemConfigRevision(
        config_json=snapshot,
        created_by=actor.credential_id,
        is_active=False,
    )
    session.add(revision)
    session.flush()

    revision.is_active = True

    for key, stored_value in normalized_changes.items():
        row = session.get(SystemConfig, key)
        if row is None:
            row = SystemConfig(key=key, value_json=stored_value, is_secret=key in SECRET_KEYS)
            session.add(row)
        else:
            row.value_json = stored_value
            row.is_secret = key in SECRET_KEYS
        session.add(
            ConfigAuditLog(
                actor_credential_id=actor.credential_id,
                config_key=key,
                secret_changed=key in SECRET_KEYS,
            )
        )
    session.commit()
    session.refresh(revision)
    return get_config_view(session)
