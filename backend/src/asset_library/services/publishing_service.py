from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from asset_library.db.models import Asset, AssetVersion
from asset_library.services.ingestion_service import assert_job_ownership, finish_attempt


def publish_version(session: Session, job_id: str, attempt_no: int | None = None) -> None:
    """Publish SQL visibility and successful job completion in one fenced transaction."""
    job = assert_job_ownership(session, job_id, attempt_no)
    version = session.get(AssetVersion, job.version_id)
    if version is None:
        raise LookupError("asset version not found")
    statement = select(Asset).where(Asset.id == version.asset_id)
    if session.get_bind().dialect.name == "mysql":
        statement = statement.with_for_update()
    asset = session.scalar(statement.execution_options(populate_existing=True))
    if asset is None:
        raise LookupError("asset not found")
    old_version = (
        session.get(AssetVersion, asset.active_version_id) if asset.active_version_id else None
    )
    if old_version and old_version.version_no > version.version_no:
        # A later revision has already been published by another worker.
        version.status = "superseded"
    else:
        version.status = "ready"
        asset.active_version_id = version.id
        asset.status = "ready"
        if old_version and old_version.id != version.id:
            old_version.status = "superseded"
    finish_attempt(session, job)
    session.commit()
