from __future__ import annotations

import copy
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from asset_library.db.models import Asset, AssetTag, AssetVersion, ContentTarget, ProcessingJob, Tag
from asset_library.domain.types import AuthContext, RuntimeConfig, StoredFile
from asset_library.processors.chunking import ParentChunk, build_child_chunks, targets_from_chunks
from asset_library.schemas.assets import (
    AssetAccepted,
    AssetDetail,
    AssetMetadataPatch,
    AssetRevisionCreate,
)
from asset_library.services.authorization_service import (
    assert_asset_authorized,
    validate_clone_authorization,
)


class AssetConflictError(ValueError):
    pass


_METADATA_FIELDS = {
    "ratio_mode",
    "ratio_class",
    "audio_kind",
    "voice_gender",
    "authorization_ref",
    "speakers",
    "people",
    "places",
    "timbre_tags",
}
_TARGET_TYPES = {
    "image": {"image_summary"},
    "video": {"video_summary", "video_segment"},
    "audio": {"audio_transcript_segment"},
    "text": {"text_child"},
}


def create_asset(
    session: Session,
    context: AuthContext,
    config: RuntimeConfig,
    asset_type: str,
    stored_file: StoredFile,
    title: str | None,
    tag_ids: list[str],
    fields: dict[str, Any],
) -> AssetAccepted:
    if asset_type not in _TARGET_TYPES:
        raise ValueError("unsupported asset type")
    if stored_file.size_bytes <= 0:
        raise ValueError("empty files are not accepted")
    _validate_asset_fields(asset_type, fields)
    if "speakers" in fields:
        raise ValueError("confirm speaker names after automatic processing using metadata PATCH")
    validate_clone_authorization(session, context, fields)
    _validate_tags(session, context.tenant_id, asset_type, tag_ids)
    asset_id, version_id, job_id = (str(uuid.uuid4()) for _ in range(3))
    now = datetime.now(UTC)
    asset = Asset(
        id=asset_id,
        tenant_id=context.tenant_id,
        project_id=context.project_id,
        asset_type=asset_type,
        title=_title(title or stored_file.original_name),
        status="processing",
        active_version_id=None,
        original_name=stored_file.original_name,
        storage_key=stored_file.storage_key,
        content_type=stored_file.content_type,
        size_bytes=stored_file.size_bytes,
        storage_root=stored_file.storage_root,
        created_at=now,
        updated_at=now,
    )
    session.add(asset)
    session.flush()
    version = AssetVersion(
        id=version_id,
        asset_id=asset_id,
        version_no=1,
        status="staging",
        content_json={},
        metadata_json=dict(fields),
        created_at=now,
    )
    session.add(version)
    session.flush()
    job = _new_job(job_id, version_id, config, "ingest", {}, now)
    session.add(job)
    session.add_all(AssetTag(asset_id=asset_id, tag_id=tag_id) for tag_id in set(tag_ids))
    session.commit()
    return AssetAccepted(
        asset_id=asset_id, version_id=version_id, job_id=job_id, status="processing"
    )


def patch_metadata(
    session: Session, context: AuthContext, asset_id: str, patch: AssetMetadataPatch
) -> AssetDetail:
    asset = _get_asset(session, context, asset_id)
    if asset.status == "processing":
        raise AssetConflictError("wait for the current processing job before editing metadata")
    values = patch.model_dump(exclude_unset=True)
    fields = values.pop("fields", {})
    _validate_metadata_keys(fields)
    if "speakers" in fields and not context.is_admin:
        raise PermissionError("administrator key required to confirm speaker names")
    tag_ids = values.pop("tag_ids", None)
    title = values.pop("title", None)
    current = _active_version(session, asset)
    if current is None and (values or fields):
        raise ValueError("asset has no published metadata to edit")
    metadata = dict(current.metadata_json or {}) if current else {}
    metadata.update(values)
    metadata.update(fields)
    _normalize_ratio_metadata(asset.asset_type, metadata)
    _validate_authorization_change(context, current.metadata_json if current else {}, metadata)
    _validate_asset_fields(
        asset.asset_type, {key: value for key, value in metadata.items() if key in _METADATA_FIELDS}
    )
    validate_clone_authorization(session, context, metadata)
    if tag_ids is not None:
        _validate_tags(session, context.tenant_id, asset.asset_type, tag_ids)
        session.execute(AssetTag.__table__.delete().where(AssetTag.asset_id == asset_id))
        session.add_all(AssetTag(asset_id=asset_id, tag_id=tag_id) for tag_id in set(tag_ids))
    if title is not None:
        asset.title = _title(title)
    if current:
        current.metadata_json = metadata
    asset.updated_at = datetime.now(UTC)
    session.commit()
    return get_asset_detail(session, context, asset_id)


def create_revision(
    session: Session,
    context: AuthContext,
    config: RuntimeConfig,
    asset_id: str,
    patch: AssetRevisionCreate,
) -> AssetAccepted:
    asset = _get_asset(session, context, asset_id)
    current = _active_version(session, asset)
    if current is None:
        raise ValueError("asset has no ready version to revise")
    if asset.status == "processing":
        raise AssetConflictError("a processing job is already pending for this asset")
    changes = patch.model_dump(exclude_unset=True)
    fields = changes.pop("fields", {})
    _validate_metadata_keys(fields)
    if "speakers" in fields and not context.is_admin:
        raise PermissionError("administrator key required to confirm speaker names")
    target_updates = changes.pop("target_updates", {})
    replacement_targets = changes.pop("replacement_targets", None)
    if not changes and not fields and not target_updates and replacement_targets is None:
        raise ValueError("revision must contain at least one change")
    if asset.asset_type == "text" and (target_updates or replacement_targets is not None):
        raise ValueError(
            "text revisions must use parent_chunks or child_chunks to preserve parent text and offsets"
        )
    if (changes and (target_updates or replacement_targets is not None)) or (
        target_updates and replacement_targets is not None
    ):
        raise ValueError("submit content fields, target_updates, or replacement_targets separately")
    _validate_content_fields(asset.asset_type, changes)
    content = copy.deepcopy(current.content_json or {})
    metadata = copy.deepcopy(current.metadata_json or {})
    content.update(changes)
    if "ocr_text" in changes:
        content["visible_text"] = changes["ocr_text"]
    if "parent_chunks" in changes:
        content["parents"] = changes["parent_chunks"]
    if "child_chunks" in changes:
        content["children"] = changes["child_chunks"]
    metadata.update(fields)
    _normalize_ratio_metadata(asset.asset_type, metadata)
    for key in changes:
        metadata[key] = content.get(key)
    _validate_authorization_change(context, current.metadata_json or {}, metadata)
    if "ocr_text" in changes:
        metadata["visible_text"] = content["visible_text"]
    _validate_asset_fields(
        asset.asset_type, {key: value for key, value in metadata.items() if key in _METADATA_FIELDS}
    )
    validate_clone_authorization(session, context, metadata)
    version_id, job_id = str(uuid.uuid4()), str(uuid.uuid4())
    old_targets = session.scalars(
        select(ContentTarget)
        .where(ContentTarget.version_id == current.id)
        .order_by(ContentTarget.order_index)
    ).all()
    old_by_id = {row.target_id: row for row in old_targets}
    if replacement_targets is not None:
        target_data = replacement_targets
    elif changes:
        target_data = _rebuild_targets(asset, content, old_targets, changes, config, version_id)
    else:
        unknown = set(target_updates) - old_by_id.keys()
        if unknown:
            raise ValueError(f"unknown target IDs in revision: {sorted(unknown)}")
        target_data = [_target_dict(row) for row in old_targets]
        for item in target_data:
            if item["target_id"] in target_updates:
                item["text"] = target_updates[item["target_id"]]
    rows = [
        _validated_target(asset.asset_type, version_id, item, index)
        for index, item in enumerate(target_data)
    ]
    if not rows and asset.asset_type != "audio":
        raise ValueError("revision must retain searchable text")
    if asset.asset_type == "text":
        parents = {p["parent_id"]: p for p in content.get("parents", [])}
        for row in rows:
            parent = parents.get(row.parent_id)
            if parent is None or row.start_char is None or row.end_char is None:
                raise ValueError("text targets require a parent and character range")
            if (
                row.end_char > len(parent["text"])
                or row.text != parent["text"][row.start_char : row.end_char]
            ):
                raise ValueError("child text must match the indicated parent slice")
        content["children"] = [_target_dict(row) for row in rows]
        metadata["parents"] = content.get("parents", [])
        metadata["children"] = content["children"]
    elif target_updates or replacement_targets is not None:
        _sync_media_content(content, metadata, asset.asset_type, rows)
    if asset.asset_type in {"video", "audio"}:
        duration = metadata.get("duration_ms")
        if isinstance(duration, int) and any(
            row.end_ms is not None and row.end_ms > duration for row in rows
        ):
            raise ValueError("segment end_ms exceeds asset duration")
    ids = [row.target_id for row in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("target IDs must be unique within a version")
    changed_ids, copied_ids = [], []
    for row in rows:
        prior = old_by_id.get(row.target_id)
        (copied_ids if prior and prior.text == row.text else changed_ids).append(row.target_id)
    # A conditional write serializes competing revisions for the same published version.
    claimed = session.execute(
        update(Asset)
        .where(
            Asset.id == asset_id,
            Asset.active_version_id == current.id,
            Asset.status != "processing",
        )
        .values(status="processing", updated_at=datetime.now(UTC)),
        execution_options={"synchronize_session": False},
    )
    if claimed.rowcount != 1:
        session.rollback()
        raise AssetConflictError("asset changed while creating the revision")
    now = datetime.now(UTC)
    version_no = (
        session.scalar(
            select(AssetVersion.version_no)
            .where(AssetVersion.asset_id == asset_id)
            .order_by(AssetVersion.version_no.desc())
            .limit(1)
        )
        or current.version_no
    )
    version = AssetVersion(
        id=version_id,
        asset_id=asset_id,
        version_no=version_no + 1,
        status="staging",
        content_json=content,
        metadata_json=metadata,
        created_at=now,
    )
    session.add(version)
    session.flush()
    session.add_all(rows)
    session.add(
        _new_job(
            job_id,
            version_id,
            config,
            "reindex",
            {
                "source_version_id": current.id,
                "changed_target_ids": changed_ids,
                "copied_target_ids": copied_ids,
                "replacement_targets": replacement_targets is not None,
            },
            now,
        )
    )
    session.commit()
    return AssetAccepted(
        asset_id=asset_id, version_id=version_id, job_id=job_id, status="processing"
    )


def retry_asset(
    session: Session, context: AuthContext, config: RuntimeConfig, asset_id: str
) -> AssetAccepted:
    if not context.is_admin:
        raise PermissionError("administrator key required")
    asset = _get_asset(session, context, asset_id)
    job = session.scalar(
        select(ProcessingJob)
        .join(AssetVersion, AssetVersion.id == ProcessingJob.version_id)
        .where(AssetVersion.asset_id == asset_id)
        .order_by(AssetVersion.version_no.desc())
        .limit(1)
    )
    if job is None or job.status != "failed":
        raise AssetConflictError("only the latest failed processing job can be retried")
    version = session.get(AssetVersion, job.version_id)
    now = datetime.now(UTC)
    # Manual retry starts a fresh model processing run under the selected configuration.
    checkpoint = {"retry_budget_start": job.attempt_count}
    if job.operation_type == "reindex":
        checkpoint.update(
            {
                key: value
                for key, value in (job.checkpoint_json or {}).items()
                if key
                in {
                    "source_version_id",
                    "changed_target_ids",
                    "copied_target_ids",
                    "replacement_targets",
                }
            }
        )
    claimed = session.execute(
        update(ProcessingJob)
        .where(ProcessingJob.id == job.id, ProcessingJob.status == "failed")
        .values(
            status="queued",
            current_stage="queued",
            next_attempt_at=now,
            lease_until=None,
            config_revision_id=config.revision_id or None,
            checkpoint_json=checkpoint,
        ),
        execution_options={"synchronize_session": False},
    )
    if claimed.rowcount != 1:
        session.rollback()
        raise AssetConflictError("job status changed while scheduling retry")
    version.status = "staging"
    asset.status = "processing"
    asset.updated_at = now
    session.commit()
    return AssetAccepted(
        asset_id=asset.id, version_id=version.id, job_id=job.id, status="processing"
    )


def get_status(session: Session, context: AuthContext, asset_id: str) -> dict[str, Any]:
    asset = _get_asset(session, context, asset_id)
    job = session.scalar(
        select(ProcessingJob)
        .join(AssetVersion, AssetVersion.id == ProcessingJob.version_id)
        .where(AssetVersion.asset_id == asset_id)
        .order_by(
            AssetVersion.version_no.desc(),
            ProcessingJob.created_at.desc(),
            ProcessingJob.id.desc(),
        )
        .limit(1)
    )
    version = _active_version(session, asset)
    if job is None:
        return {
            "asset_id": asset_id,
            "type": asset.asset_type,
            "status": "ready" if version else asset.status,
            "version": version.id if version else None,
        }
    return {
        "asset_id": asset_id,
        "type": asset.asset_type,
        "status": "processing"
        if job.status in {"queued", "running", "retry_wait"}
        else ("ready" if version else "failed"),
        "current_stage": job.current_stage,
        "progress": job.progress,
        "version": version.id if version else None,
        "error": job.last_error_json,
        "retryable": job.status in {"retry_wait", "failed"},
    }


def get_asset_detail(
    session: Session,
    context: AuthContext,
    asset_id: str,
    version_id: str | None = None,
    parent_id: str | None = None,
) -> AssetDetail:
    asset = _get_asset(session, context, asset_id)
    if version_id:
        version = session.scalar(
            select(AssetVersion).where(
                AssetVersion.id == version_id,
                AssetVersion.asset_id == asset.id,
                AssetVersion.status.in_(("ready", "superseded")),
            )
        )
        if version is None:
            raise LookupError("published asset version not found")
    else:
        version = _active_version(session, asset)
    if version:
        assert_asset_authorized(session, context, asset, dict(version.metadata_json or {}))
    tag_ids = list(
        session.scalars(select(AssetTag.tag_id).where(AssetTag.asset_id == asset_id)).all()
    )
    content = copy.deepcopy(version.content_json or {}) if version else {}
    if version:
        stmt = select(ContentTarget).where(ContentTarget.version_id == version.id)
        if parent_id:
            stmt = stmt.where(ContentTarget.parent_id == parent_id)
        targets = session.scalars(stmt.order_by(ContentTarget.order_index)).all()
        if parent_id and not targets:
            raise LookupError("parent chunk not found")
        content["targets"] = [_target_dict(row) for row in targets]
        if parent_id:
            content["parents"] = [
                p for p in content.get("parents", []) if p.get("parent_id") == parent_id
            ]
            content["children"] = [
                p for p in content.get("children", []) if p.get("parent_id") == parent_id
            ]
    return AssetDetail(
        asset_id=asset.id,
        type=asset.asset_type,
        title=asset.title,
        tag_ids=tag_ids,
        status="ready" if version else asset.status,
        version=version.id if version else None,
        content=content,
        metadata=dict(version.metadata_json or {}) if version else {},
    )


def get_scoped_asset(session: Session, context: AuthContext, asset_id: str) -> Asset:
    return _get_asset(session, context, asset_id)


def _get_asset(session: Session, context: AuthContext, asset_id: str) -> Asset:
    asset = session.scalar(
        select(Asset).where(
            Asset.id == asset_id,
            Asset.tenant_id == context.tenant_id,
            Asset.project_id == context.project_id,
        )
    )
    if asset is None:
        raise LookupError("asset not found")
    assert_asset_authorized(session, context, asset)
    return asset


def _active_version(session: Session, asset: Asset) -> AssetVersion | None:
    return session.get(AssetVersion, asset.active_version_id) if asset.active_version_id else None


def _new_job(job_id, version_id, config, operation, checkpoint, now):
    return ProcessingJob(
        id=job_id,
        version_id=version_id,
        operation_type=operation,
        status="queued",
        current_stage="queued",
        progress=0.0,
        attempt_count=0,
        next_attempt_at=now,
        config_revision_id=config.revision_id or None,
        checkpoint_json=checkpoint,
        created_at=now,
    )


def _target_dict(row: ContentTarget) -> dict[str, Any]:
    return {
        key: getattr(row, key)
        for key in (
            "target_id",
            "target_type",
            "text",
            "order_index",
            "start_ms",
            "end_ms",
            "parent_id",
            "child_id",
            "heading_path",
            "start_char",
            "end_char",
        )
    } | {"metadata": dict(row.metadata_json or {})}


def _validated_target(asset_type, version_id, item, index):
    if not isinstance(item, dict):
        raise ValueError("targets must be JSON objects")
    text, target_type = item.get("text"), item.get("target_type")
    if item.get("heading_path") is not None and (
        not isinstance(item["heading_path"], str) or len(item["heading_path"]) > 2048
    ):
        raise ValueError("heading_path must be a string of at most 2048 characters")
    if (
        not isinstance(text, str)
        or not text.strip()
        or target_type not in _TARGET_TYPES[asset_type]
    ):
        raise ValueError("target requires non-empty text and a target_type matching the asset type")
    target_id = str(item.get("target_id") or uuid.uuid4())
    if not target_id.strip():
        raise ValueError("target_id cannot be blank")
    if len(target_id) > 128:
        raise ValueError("target_id must contain at most 128 characters")
    for key in ("parent_id", "child_id"):
        if item.get(key) is not None and (not isinstance(item[key], str) or len(item[key]) > 128):
            raise ValueError(f"{key} must be a string of at most 128 characters")
    order = item.get("order_index", index)
    if not isinstance(order, int) or isinstance(order, bool) or order < 0:
        raise ValueError("order_index must be a non-negative integer")
    _validate_span(item, "start_ms", "end_ms")
    _validate_span(item, "start_char", "end_char")
    if target_type == "text_child" and not item.get("parent_id"):
        raise ValueError("text child target requires parent_id")
    if (
        target_type in {"video_segment", "audio_transcript_segment"}
        and item.get("start_ms") is None
    ):
        raise ValueError("timed segments require start_ms and end_ms")
    metadata = item.get("metadata", {})
    if not isinstance(metadata, dict):
        raise ValueError("target metadata must be a JSON object")
    return ContentTarget(
        version_id=version_id,
        target_id=target_id,
        asset_type=asset_type,
        target_type=target_type,
        text=text if target_type == "text_child" else text.strip(),
        order_index=order,
        metadata_json=metadata,
        **{
            key: item.get(key)
            for key in (
                "start_ms",
                "end_ms",
                "parent_id",
                "child_id",
                "heading_path",
                "start_char",
                "end_char",
            )
        },
    )


def _validate_span(item, start_key, end_key):
    start, end = item.get(start_key), item.get(end_key)
    if start is None and end is None:
        return
    if (
        any(
            not isinstance(value, int) or isinstance(value, bool) or value < 0
            for value in (start, end)
        )
        or end < start
    ):
        raise ValueError(
            f"{start_key} and {end_key} must be non-negative integers with end >= start"
        )


def _rebuild_targets(asset, content, old_targets, changes, config, version_id):
    existing = [_target_dict(row) for row in old_targets]
    if asset.asset_type == "image":
        text = "\n".join(
            str(content.get(key) or "").strip() for key in ("description", "visible_text")
        ).strip()
        return (
            [
                {
                    "target_id": old_targets[0].target_id if old_targets else str(uuid.uuid4()),
                    "target_type": "image_summary",
                    "text": text,
                    "metadata": {
                        "description": content.get("description", ""),
                        "visible_text": content.get("visible_text", ""),
                    },
                }
            ]
            if text
            else []
        )
    if asset.asset_type in {"video", "audio"}:
        result = existing
        if "summary" in changes:
            previous = next(
                (row for row in old_targets if row.target_type == "video_summary"), None
            )
            result = [row for row in result if row["target_type"] != "video_summary"]
            if content.get("summary"):
                result.append(
                    {
                        "target_id": previous.target_id if previous else str(uuid.uuid4()),
                        "target_type": "video_summary",
                        "text": content["summary"],
                        "order_index": 0,
                    }
                )
        for field_name, kind in (
            ("video_segments", "vision"),
            ("transcript_segments", "transcript"),
        ):
            if field_name not in changes:
                continue

            def matching(item):
                return (
                    item["target_type"] == "audio_transcript_segment"
                    if asset.asset_type == "audio"
                    else (
                        item["target_type"] == "video_segment"
                        and (
                            (item.get("metadata", {}).get("content_kind") == "transcript")
                            == (kind == "transcript")
                        )
                    )
                )

            previous = [row for row in result if matching(row)]
            result = [row for row in result if not matching(row)]
            for index, segment in enumerate(content.get(field_name) or []):
                if not isinstance(segment, dict):
                    raise ValueError("segments must be JSON objects")
                text = segment.get("text") or segment.get("description") or segment.get("summary")
                row = {
                    "target_id": segment.get("target_id")
                    or (
                        previous[index]["target_id"] if index < len(previous) else str(uuid.uuid4())
                    ),
                    "target_type": "audio_transcript_segment"
                    if asset.asset_type == "audio"
                    else "video_segment",
                    "text": text,
                    "start_ms": segment.get("start_ms"),
                    "end_ms": segment.get("end_ms"),
                    "order_index": len(result) + 1,
                    "metadata": {
                        key: value
                        for key, value in segment.items()
                        if key
                        not in {"text", "description", "summary", "start_ms", "end_ms", "target_id"}
                    },
                }
                row["metadata"]["content_kind"] = kind
                result.append(row)
        return result
    parents = content.get("parents", [])
    if "parent_chunks" in changes:
        parsed_parents = []
        for index, parent in enumerate(parents):
            if (
                not isinstance(parent, dict)
                or not isinstance(parent.get("text"), str)
                or not parent["text"].strip()
            ):
                raise ValueError("parent chunks require non-empty text")
            parent_id = str(parent.get("parent_id") or uuid.uuid4())
            if not parent_id.strip() or len(parent_id) > 128:
                raise ValueError("parent_id must contain between 1 and 128 characters")
            start = parent.get("start_char", 0)
            end = parent.get("end_char", start + len(parent["text"]))
            _validate_span({"start_char": start, "end_char": end}, "start_char", "end_char")
            parsed_parents.append(
                ParentChunk(
                    parent_id, parent["text"], parent.get("heading_path"), index, start, end
                )
            )
        if len({parent.parent_id for parent in parsed_parents}) != len(parsed_parents):
            raise ValueError("parent IDs must be unique")
        children = build_child_chunks(
            parsed_parents,
            asset_id=asset.id,
            version_id=version_id,
            max_chars=config.child_chunk_chars,
            overlap_chars=config.chunk_overlap_chars,
        )
        result = [
            {
                key: getattr(target, key)
                for key in (
                    "target_id",
                    "target_type",
                    "text",
                    "order_index",
                    "parent_id",
                    "child_id",
                    "heading_path",
                    "start_char",
                    "end_char",
                )
            }
            | {"metadata": target.metadata}
            for target in targets_from_chunks(children)
        ]
        content["parents"] = [
            {
                key: getattr(parent, key)
                for key in (
                    "parent_id",
                    "text",
                    "heading_path",
                    "order_index",
                    "start_char",
                    "end_char",
                )
            }
            for parent in parsed_parents
        ]
        content["children"] = result
        if "child_chunks" in changes:
            content["children"] = changes["child_chunks"]
        if "child_chunks" not in changes:
            unchanged = {
                (row.parent_id, row.text, row.start_char, row.end_char): row for row in old_targets
            }
            for item in result:
                prior = unchanged.get(
                    (item["parent_id"], item["text"], item["start_char"], item["end_char"])
                )
                if prior:
                    item["target_id"] = prior.target_id
                    item["child_id"] = prior.child_id
            return result
    parent_by_id = {p.get("parent_id"): p for p in content.get("parents", [])}
    parent_ids = set(parent_by_id)
    result = []
    for index, child in enumerate(content.get("children", [])):
        if not isinstance(child, dict):
            raise ValueError("child chunks must be JSON objects")
        if child.get("parent_id") not in parent_ids:
            raise ValueError("child chunk references an unknown parent")
        _validate_span(child, "start_char", "end_char")
        parent_text = parent_by_id[child["parent_id"]].get("text", "")
        start, end = child.get("start_char"), child.get("end_char")
        if (
            start is None
            or end is None
            or end > len(parent_text)
            or child.get("text") != parent_text[start:end]
        ):
            raise ValueError(
                "child text must match its parent slice using parent-relative start_char and end_char"
            )
        child_id = str(child.get("child_id") or child.get("target_id") or uuid.uuid4())
        result.append(
            {
                **child,
                "target_id": child_id,
                "child_id": child_id,
                "target_type": "text_child",
                "order_index": child.get("order_index", index),
            }
        )
    for parent_id, parent in parent_by_id.items():
        spans = sorted(
            (row["start_char"], row["end_char"]) for row in result if row["parent_id"] == parent_id
        )
        covered = 0
        for start, end in spans:
            if start > covered:
                raise ValueError("child chunks leave a gap in parent text")
            covered = max(covered, end)
        if covered != len(parent.get("text", "")):
            raise ValueError("child chunks must cover their entire parent text")
    return result


def _sync_media_content(content, metadata, asset_type, rows):
    if asset_type == "image":
        content["description"] = rows[0].text if rows else ""
        content["visible_text"] = ""
        metadata.update(description=content["description"], visible_text="")
        return
    if asset_type == "video":
        content["summary"] = next(
            (row.text for row in rows if row.target_type == "video_summary"), ""
        )
        metadata["summary"] = content["summary"]
    for key, transcript in (("transcript_segments", True), ("video_segments", False)):
        if asset_type == "audio" and not transcript:
            continue
        segments = [
            {
                "target_id": row.target_id,
                "text": row.text,
                "start_ms": row.start_ms,
                "end_ms": row.end_ms,
                **(row.metadata_json or {}),
            }
            for row in rows
            if row.target_type != "video_summary"
            and (
                asset_type == "audio"
                or ((row.metadata_json or {}).get("content_kind") == "transcript") == transcript
            )
        ]
        content[key] = segments
        metadata[key] = segments


def _validate_tags(session, tenant_id, asset_type, tag_ids):
    tags = (
        session.scalars(
            select(Tag).where(
                Tag.id.in_(set(tag_ids)),
                Tag.tenant_id == tenant_id,
                Tag.asset_type == asset_type,
                Tag.is_active.is_(True),
            )
        ).all()
        if tag_ids
        else []
    )
    if len(tags) != len(set(tag_ids)):
        raise ValueError("one or more tags are missing, disabled, or belong to another asset type")


def _title(value):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 500:
        raise ValueError("title must contain between 1 and 500 characters")
    return value.strip()


def _normalize_ratio_metadata(asset_type: str, metadata: dict[str, Any]) -> None:
    if asset_type in {"image", "video"}:
        metadata.setdefault("ratio_mode", "auto")
        if metadata["ratio_mode"] == "auto" and metadata.get("actual_ratio_class"):
            metadata["ratio_class"] = metadata["actual_ratio_class"]


def _validate_metadata_keys(fields):
    unknown = set(fields) - _METADATA_FIELDS
    if unknown:
        raise ValueError(f"unsupported metadata fields: {sorted(unknown)}")


def _validate_authorization_change(context, previous, metadata):
    if previous.get("audio_kind") == "clone" and metadata.get("audio_kind") != "clone":
        raise PermissionError("clone audio cannot be reclassified to bypass its authorization")
    if (
        previous.get("authorization_ref") != metadata.get("authorization_ref")
        and not context.is_admin
    ):
        raise PermissionError("administrator key required to change voice authorization")


def _validate_asset_fields(asset_type, fields):
    _validate_metadata_keys(fields)
    if asset_type not in _TARGET_TYPES:
        raise ValueError("unsupported asset type")
    if any(key in fields for key in {"ratio_mode", "ratio_class"}) and asset_type not in {
        "image",
        "video",
    }:
        raise ValueError("ratio fields apply only to images and videos")
    if fields.get("ratio_mode", "auto") not in {"auto", "manual"}:
        raise ValueError("ratio_mode must be auto or manual")
    if fields.get("ratio_class") is not None and fields["ratio_class"] not in {
        "9:16",
        "16:9",
        "1:1",
        "4:3",
        "3:4",
        "other",
    }:
        raise ValueError("unsupported ratio_class")
    if fields.get("ratio_mode") == "manual" and not fields.get("ratio_class"):
        raise ValueError("ratio_class is required when ratio_mode is manual")
    for key in {"people", "places", "speakers", "timbre_tags"} & fields.keys():
        if not isinstance(fields[key], list) or any(
            not isinstance(item, (str, dict)) for item in fields[key]
        ):
            raise ValueError(f"{key} must be an array of names or structured objects")
    if set(fields) & {"people", "places"} and asset_type not in {"image", "video"}:
        raise ValueError("people and places apply only to image and video assets")
    if asset_type == "audio":
        if fields.get("audio_kind") not in {"other", "clone"}:
            raise ValueError("audio_kind must be other or clone")
        if fields.get("audio_kind") == "clone" and (
            fields.get("voice_gender") not in {"male", "female"}
            or not fields.get("authorization_ref")
        ):
            raise ValueError("clone audio requires voice_gender and authorization_ref")
    elif set(fields) & {
        "audio_kind",
        "voice_gender",
        "authorization_ref",
        "speakers",
        "timbre_tags",
    }:
        raise ValueError("audio fields apply only to audio assets")


def _validate_content_fields(asset_type, changes):
    allowed = {
        "image": {"description", "ocr_text"},
        "video": {"summary", "video_segments", "transcript_segments"},
        "audio": {"transcript_segments"},
        "text": {"parent_chunks", "child_chunks"},
    }[asset_type]
    if set(changes) - allowed:
        raise ValueError("content fields do not match the asset type")
    for key, value in changes.items():
        if key in {"summary", "description", "ocr_text"} and not isinstance(value, str):
            raise ValueError(f"{key} must be a string")
        if key.endswith(("segments", "chunks")) and (
            not isinstance(value, list) or any(not isinstance(item, dict) for item in value)
        ):
            raise ValueError(f"{key} must be a list of objects")
    if any(value is None for value in changes.values()):
        raise ValueError(
            "content changes cannot be null, use an empty string or list to clear content"
        )
