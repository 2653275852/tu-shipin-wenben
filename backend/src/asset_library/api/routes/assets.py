from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from asset_library.api.deps import get_auth_context, get_db_session
from asset_library.domain.types import AuthContext
from asset_library.schemas.assets import (
    AssetAccepted,
    AssetDetail,
    AssetMetadataPatch,
    AssetRevisionCreate,
    AssetStatus,
    DownloadUrlResponse,
)
from asset_library.services.asset_service import (
    AssetConflictError,
    create_asset,
    create_revision,
    get_asset_detail,
    get_scoped_asset,
    get_status,
    patch_metadata,
    retry_asset,
)
from asset_library.services.config_service import get_active_config
from asset_library.storage.local_files import LocalFileStorage

router = APIRouter(prefix="/v1/assets", tags=["assets"])


@router.post("", response_model=AssetAccepted, status_code=status.HTTP_202_ACCEPTED)
async def upload_asset(
    type: str = Form(...),
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    tag_ids: str = Form(default="[]"),
    fields: str = Form(default="{}"),
    context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_db_session),
) -> AssetAccepted:
    if type not in {"video", "image", "audio", "text"}:
        raise HTTPException(status_code=422, detail="type must be video, image, audio, or text")
    try:
        _validate_upload_type(type, file)
        parsed_tags = _json_list(tag_ids, "tag_ids")
        parsed_fields = _json_object(fields, "fields")
        config = get_active_config(session)
        storage = LocalFileStorage(config)
        stored = await storage.save_upload(file, context.tenant_id)
        try:
            return create_asset(
                session, context, config, type, stored, title, parsed_tags, parsed_fields
            )
        except Exception:
            storage.remove_asset(stored.storage_key)
            raise
    except AssetConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.patch("/{asset_id}", response_model=AssetDetail)
def patch_asset_metadata(
    asset_id: str,
    payload: AssetMetadataPatch,
    context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_db_session),
) -> AssetDetail:
    try:
        return patch_metadata(session, context, asset_id, payload)
    except AssetConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post(
    "/{asset_id}/revisions", response_model=AssetAccepted, status_code=status.HTTP_202_ACCEPTED
)
def create_asset_revision(
    asset_id: str,
    payload: AssetRevisionCreate,
    context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_db_session),
) -> AssetAccepted:
    try:
        config = get_active_config(session)
        return create_revision(session, context, config, asset_id, payload)
    except AssetConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post(
    "/{asset_id}/retry", response_model=AssetAccepted, status_code=status.HTTP_202_ACCEPTED
)
def retry_asset_processing(
    asset_id: str,
    context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_db_session),
) -> AssetAccepted:
    try:
        return retry_asset(session, context, get_active_config(session), asset_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AssetConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/{asset_id}/status", response_model=AssetStatus)
def get_asset_status(
    asset_id: str,
    context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_db_session),
) -> dict:
    try:
        return get_status(session, context, asset_id)
    except AssetConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{asset_id}", response_model=AssetDetail)
def get_asset(
    asset_id: str,
    version_id: str | None = None,
    parent_id: str | None = None,
    context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_db_session),
) -> AssetDetail:
    try:
        return get_asset_detail(session, context, asset_id, version_id, parent_id)
    except AssetConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{asset_id}/download-url", response_model=DownloadUrlResponse)
def get_download_url(
    asset_id: str,
    context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_db_session),
) -> DownloadUrlResponse:
    try:
        asset = get_scoped_asset(session, context, asset_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    expires_at = datetime.now(UTC) + timedelta(minutes=10)
    expiry_epoch = int(expires_at.timestamp())
    from asset_library.core.security import sign_download

    token = sign_download(asset.storage_key, expiry_epoch)
    return DownloadUrlResponse(
        url=f"/v1/assets/{asset_id}/file?expires_at={expiry_epoch}&token={token}",
        expires_at=expires_at.isoformat(),
    )


@router.get("/{asset_id}/file")
def download_asset(
    asset_id: str,
    expires_at: int,
    token: str,
    context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_db_session),
):
    try:
        asset = get_scoped_asset(session, context, asset_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    from asset_library.core.security import verify_download_signature

    if not verify_download_signature(asset.storage_key, expires_at, token, secret=None):
        raise HTTPException(status_code=403, detail="download URL is invalid or expired")
    config = get_active_config(session)
    path = LocalFileStorage(config).resolve(asset.storage_key, root=asset.storage_root)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="original file not found")
    return FileResponse(path, media_type=asset.content_type, filename=asset.original_name)


def _json_list(raw: str, field_name: str) -> list[str]:
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{field_name} must be a JSON array") from exc
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ValueError(f"{field_name} must be a string array")
    return value


def _json_object(raw: str, field_name: str) -> dict:
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{field_name} must be a JSON object") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{field_name} must be a JSON object")
    return value


def _validate_upload_type(asset_type: str, upload: UploadFile) -> None:
    suffix = Path(upload.filename or "").suffix.lower()
    extensions = {
        "text": {".txt", ".md", ".markdown", ".docx"},
        "image": {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"},
        "video": {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"},
        "audio": {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac", ".opus", ".webm"},
    }
    if suffix not in extensions[asset_type]:
        raise ValueError("file extension does not match the asset type")
    mime = (upload.content_type or "application/octet-stream").lower().split(";", 1)[0]
    if mime != "application/octet-stream":
        allowed = {
            "text": mime.startswith("text/")
            or mime
            in {
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                "application/markdown",
            },
            "image": mime.startswith("image/"),
            "video": mime.startswith("video/"),
            "audio": mime.startswith("audio/") or mime in {"video/webm", "application/ogg"},
        }
        if not allowed[asset_type]:
            raise ValueError("content type does not match the asset type")
