from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import and_, case, exists, func, or_, select
from sqlalchemy.orm import Session, aliased

from asset_library.db.models import (
    Asset,
    AssetTag,
    AssetVersion,
    ProcessingJob,
    Project,
    Tag,
    Tenant,
    VoiceAuthorization,
)
from asset_library.domain.types import AuthContext
from asset_library.schemas.console import (
    AdminTagView,
    AssetListItem,
    AssetPage,
    IdentityView,
    JobItem,
    JobPage,
    JobSummary,
    Overview,
    VersionView,
)
from asset_library.services.asset_service import get_scoped_asset


def get_identity(session: Session, context: AuthContext) -> IdentityView:
    project = session.get(Project, context.project_id)
    tenant = session.get(Tenant, context.tenant_id)
    return IdentityView(
        tenant_id=context.tenant_id,
        tenant_name=tenant.name,
        project_id=context.project_id,
        project_name=project.name,
        credential_id=context.credential_id,
        role=context.role,
        is_admin=context.is_admin,
    )


def _latest_version_id():
    latest = aliased(AssetVersion)
    return (
        select(latest.id)
        .where(latest.asset_id == Asset.id)
        .order_by(latest.version_no.desc())
        .limit(1)
        .correlate(Asset)
        .scalar_subquery()
    )


def _version_authorized(version, context: AuthContext):
    kind = version.metadata_json["audio_kind"].as_string()
    reference = version.metadata_json["authorization_ref"].as_string()
    grant = exists(
        select(VoiceAuthorization.id).where(
            VoiceAuthorization.tenant_id == context.tenant_id,
            VoiceAuthorization.project_id == context.project_id,
            VoiceAuthorization.reference == reference,
            VoiceAuthorization.is_active.is_(True),
            or_(
                VoiceAuthorization.expires_at.is_(None),
                VoiceAuthorization.expires_at > datetime.now(UTC),
            ),
        )
    )
    return or_(kind.is_(None), kind != "clone", grant)


def _asset_scope(context: AuthContext):
    current = aliased(AssetVersion)
    # Match detail/download policy, which checks the active version or latest pending version.
    restricted = exists(
        select(current.id).where(
            current.id == func.coalesce(Asset.active_version_id, _latest_version_id()),
            ~_version_authorized(current, context),
        )
    )
    return and_(
        Asset.tenant_id == context.tenant_id,
        Asset.project_id == context.project_id,
        or_(Asset.asset_type != "audio", ~restricted),
    )


def _job_query(context: AuthContext):
    return (
        select(ProcessingJob, AssetVersion, Asset)
        .join(AssetVersion, AssetVersion.id == ProcessingJob.version_id)
        .join(Asset, Asset.id == AssetVersion.asset_id)
        .where(
            _asset_scope(context),
            or_(Asset.asset_type != "audio", _version_authorized(AssetVersion, context)),
        )
    )


def _processing_status(context: AuthContext):
    job = aliased(ProcessingJob)
    version = aliased(AssetVersion)
    latest_status = (
        select(job.status)
        .join(version, version.id == job.version_id)
        .where(
            version.asset_id == Asset.id,
            or_(Asset.asset_type != "audio", _version_authorized(version, context)),
        )
        .order_by(version.version_no.desc(), job.id.desc())
        .limit(1)
        .correlate(Asset)
        .scalar_subquery()
    )
    return case(
        (latest_status.in_(("queued", "running", "retry_wait")), "processing"),
        (latest_status == "failed", "failed"),
        (latest_status == "succeeded", "ready"),
        else_=Asset.status,
    )


def _job_summary(job: ProcessingJob, version: AssetVersion, latest_id: str | None) -> JobSummary:
    return JobSummary(
        job_id=job.id,
        version_id=version.id,
        version_no=version.version_no,
        status=job.status,
        current_stage=job.current_stage,
        progress=job.progress,
        attempt_count=job.attempt_count,
        next_attempt_at=job.next_attempt_at,
        error=job.last_error_json,
        operation_type=job.operation_type,
        created_at=job.created_at,
        is_latest=version.id == latest_id,
    )


def _latest_ids(session: Session, asset_ids: list[str]) -> dict[str, str]:
    rows = session.execute(
        select(AssetVersion.asset_id, AssetVersion.id)
        .where(AssetVersion.asset_id.in_(asset_ids))
        .order_by(AssetVersion.version_no.desc())
    ).all()
    result = {}
    for asset_id, version_id in rows:
        result.setdefault(asset_id, version_id)
    return result


def list_assets(
    session: Session,
    context: AuthContext,
    *,
    page: int,
    page_size: int,
    asset_type: str | None = None,
    status: str | None = None,
    q: str | None = None,
    tag_id: str | None = None,
) -> AssetPage:
    conditions = [_asset_scope(context)]
    processing_status = _processing_status(context)
    if asset_type:
        conditions.append(Asset.asset_type == asset_type)
    if status:
        conditions.append(processing_status == status)
    if q:
        conditions.append(Asset.title.icontains(q, autoescape=True))
    if tag_id:
        conditions.append(
            exists(
                select(AssetTag.asset_id).where(
                    AssetTag.asset_id == Asset.id, AssetTag.tag_id == tag_id
                )
            )
        )
    total = session.scalar(select(func.count()).select_from(Asset).where(*conditions)) or 0
    rows = session.execute(
        select(Asset, processing_status)
        .where(*conditions)
        .order_by(Asset.created_at.desc(), Asset.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    assets = [asset for asset, _ in rows]
    ids = [asset.id for asset in assets]
    tags: dict[str, list[str]] = {}
    for asset_id, row_tag_id in session.execute(
        select(AssetTag.asset_id, AssetTag.tag_id)
        .where(AssetTag.asset_id.in_(ids))
        .order_by(AssetTag.tag_id)
    ):
        tags.setdefault(asset_id, []).append(row_tag_id)
    latest_ids = _latest_ids(session, ids)
    jobs = {}
    for job, version, _ in session.execute(
        _job_query(context)
        .where(Asset.id.in_(ids))
        .order_by(AssetVersion.version_no.desc(), ProcessingJob.id.desc())
    ):
        jobs.setdefault(
            version.asset_id, _job_summary(job, version, latest_ids.get(version.asset_id))
        )
    return AssetPage(
        total=total,
        page=page,
        page_size=page_size,
        items=[
            AssetListItem(
                asset_id=asset.id,
                type=asset.asset_type,
                title=asset.title,
                original_name=asset.original_name,
                size_bytes=asset.size_bytes,
                content_type=asset.content_type,
                status=visible_status,
                active_version_id=asset.active_version_id,
                created_at=asset.created_at,
                updated_at=asset.updated_at,
                tag_ids=tags.get(asset.id, []),
                latest_job=jobs.get(asset.id),
            )
            for asset, visible_status in rows
        ],
    )


def list_jobs(
    session: Session,
    context: AuthContext,
    *,
    page: int,
    page_size: int,
    status: str | None = None,
    asset_type: str | None = None,
    asset_id: str | None = None,
) -> JobPage:
    query = _job_query(context)
    if status:
        query = query.where(ProcessingJob.status == status)
    if asset_type:
        query = query.where(Asset.asset_type == asset_type)
    if asset_id:
        query = query.where(Asset.id == asset_id)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = session.execute(
        query.order_by(ProcessingJob.created_at.desc(), ProcessingJob.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    latest_ids = _latest_ids(session, [asset.id for _, _, asset in rows])
    return JobPage(
        total=total,
        page=page,
        page_size=page_size,
        items=[
            JobItem(
                **_job_summary(job, version, latest_ids.get(asset.id)).model_dump(),
                asset_id=asset.id,
                title=asset.title,
                type=asset.asset_type,
                active_version_id=asset.active_version_id,
            )
            for job, version, asset in rows
        ],
    )


def get_overview(session: Session, context: AuthContext) -> Overview:
    processing_status = _processing_status(context)
    total, ready, processing, failed, size = session.execute(
        select(
            func.count(),
            func.sum(case((Asset.active_version_id.is_not(None), 1), else_=0)),
            func.sum(case((processing_status == "processing", 1), else_=0)),
            func.sum(case((processing_status == "failed", 1), else_=0)),
            func.sum(Asset.size_bytes),
        ).where(_asset_scope(context))
    ).one()
    by_type = {kind: 0 for kind in ("image", "video", "audio", "text")}
    by_type.update(
        session.execute(
            select(Asset.asset_type, func.count())
            .where(_asset_scope(context))
            .group_by(Asset.asset_type)
        ).all()
    )
    return Overview(
        total_assets=total,
        ready_assets=ready or 0,
        processing_assets=processing or 0,
        failed_assets=failed or 0,
        total_bytes=size or 0,
        by_type=by_type,
        recent_jobs=list_jobs(session, context, page=1, page_size=5).items,
    )


def list_admin_tags(
    session: Session, context: AuthContext, asset_type: str | None
) -> list[AdminTagView]:
    query = select(Tag).where(Tag.tenant_id == context.tenant_id)
    if asset_type:
        query = query.where(Tag.asset_type == asset_type)
    return [
        AdminTagView(
            tag_id=tag.id,
            name=tag.name,
            parent_tag_id=tag.parent_id,
            type=tag.asset_type,
            is_active=tag.is_active,
            order_index=tag.order_index,
        )
        for tag in session.scalars(
            query.order_by(Tag.asset_type, Tag.order_index, Tag.name, Tag.id)
        )
    ]


def list_versions(session: Session, context: AuthContext, asset_id: str) -> list[VersionView]:
    asset = get_scoped_asset(session, context, asset_id)
    query = select(AssetVersion).where(AssetVersion.asset_id == asset.id)
    if asset.asset_type == "audio":
        query = query.where(_version_authorized(AssetVersion, context))
    return [
        VersionView(
            version_id=row.id,
            version_no=row.version_no,
            status=row.status,
            is_active=asset.active_version_id == row.id,
            created_at=row.created_at,
        )
        for row in session.scalars(query.order_by(AssetVersion.version_no.desc()))
    ]
