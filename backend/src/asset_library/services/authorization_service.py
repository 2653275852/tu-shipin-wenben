from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from asset_library.db.models import Asset, AssetVersion, VoiceAuthorization
from asset_library.domain.types import AuthContext


def validate_clone_authorization(
    session: Session, context: AuthContext, fields: dict[str, Any]
) -> None:
    if fields.get("audio_kind") != "clone":
        return
    reference = fields.get("authorization_ref")
    if not isinstance(reference, str) or not reference.strip():
        raise PermissionError("clone audio requires a registered authorization reference")
    grant = session.scalar(
        select(VoiceAuthorization).where(
            VoiceAuthorization.tenant_id == context.tenant_id,
            VoiceAuthorization.project_id == context.project_id,
            VoiceAuthorization.reference == reference,
            VoiceAuthorization.is_active.is_(True),
        )
    )
    if grant is None:
        raise PermissionError("voice authorization is unavailable for this project")
    expiry = grant.expires_at
    if expiry is not None:
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=UTC)
        if expiry <= datetime.now(UTC):
            raise PermissionError("voice authorization has expired")


def assert_asset_authorized(
    session: Session,
    context: AuthContext,
    asset: Asset,
    metadata: dict[str, Any] | None = None,
) -> None:
    if asset.tenant_id != context.tenant_id or asset.project_id != context.project_id:
        raise PermissionError("asset is unavailable for this project")
    if asset.asset_type != "audio":
        return
    if metadata is None:
        version = (
            session.get(AssetVersion, asset.active_version_id) if asset.active_version_id else None
        )
        if version is None:
            version = session.scalar(
                select(AssetVersion)
                .where(AssetVersion.asset_id == asset.id)
                .order_by(AssetVersion.version_no.desc())
                .limit(1)
            )
        metadata = dict(version.metadata_json or {}) if version else {}
    validate_clone_authorization(session, context, metadata)
