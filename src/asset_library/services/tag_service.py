from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from asset_library.db.models import Asset, AssetTag, Tag
from asset_library.domain.types import AuthContext
from asset_library.schemas.assets import TagCreate, TagMoveRequest, TagPatch


def list_tags(session: Session, context: AuthContext, asset_type: str) -> list[Tag]:
    return list(
        session.scalars(
            select(Tag)
            .where(
                Tag.tenant_id == context.tenant_id,
                Tag.asset_type == asset_type,
                Tag.is_active.is_(True),
            )
            .order_by(Tag.order_index, Tag.name)
        ).all()
    )


def create_tag(session: Session, context: AuthContext, payload: TagCreate) -> Tag:
    if not payload.name.strip():
        raise ValueError("tag name cannot be blank")
    if payload.parent_tag_id:
        parent = session.scalar(
            select(Tag).where(Tag.id == payload.parent_tag_id, Tag.tenant_id == context.tenant_id)
        )
        if parent is None or not parent.is_active or parent.asset_type != payload.type:
            raise ValueError("parent tag must belong to the same tenant and asset type")
    row = Tag(
        tenant_id=context.tenant_id,
        asset_type=payload.type,
        name=payload.name.strip(),
        parent_id=payload.parent_tag_id,
        order_index=payload.order_index,
        is_active=True,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def update_tag(session: Session, context: AuthContext, tag_id: str, payload: TagPatch) -> Tag:
    row = _get_tag(session, context.tenant_id, tag_id)
    changes = payload.model_dump(exclude_unset=True)
    if any(value is None for value in changes.values()):
        raise ValueError("tag changes cannot be null")
    if "name" in changes and not changes["name"].strip():
        raise ValueError("tag name cannot be blank")
    for key, value in changes.items():
        setattr(row, key, value.strip() if key == "name" and value is not None else value)
    session.commit()
    session.refresh(row)
    return row


def move_assets(session: Session, context: AuthContext, payload: TagMoveRequest) -> int:
    if payload.source_tag_id == payload.target_tag_id:
        raise ValueError("source and target tags must differ")
    source = _get_tag(session, context.tenant_id, payload.source_tag_id)
    target = _get_tag(session, context.tenant_id, payload.target_tag_id)
    if not target.is_active or source.asset_type != target.asset_type:
        raise ValueError("target tag must be enabled and use the same asset type")
    asset_ids = set(payload.asset_ids)
    assets = session.scalars(
        select(Asset).where(
            Asset.id.in_(asset_ids),
            Asset.tenant_id == context.tenant_id,
            Asset.project_id == context.project_id,
            Asset.asset_type == source.asset_type,
        )
    ).all()
    if len(assets) != len(asset_ids):
        raise LookupError("one or more assets were not found in this project")
    source_rows = session.scalars(
        select(AssetTag).where(AssetTag.asset_id.in_(asset_ids), AssetTag.tag_id == source.id)
    ).all()
    selected = {row.asset_id for row in source_rows}
    if selected:
        session.execute(
            delete(AssetTag).where(AssetTag.asset_id.in_(selected), AssetTag.tag_id == source.id)
        )
        for asset_id in selected:
            exists = session.scalar(
                select(AssetTag.asset_id).where(
                    AssetTag.asset_id == asset_id, AssetTag.tag_id == target.id
                )
            )
            if exists is None:
                session.add(AssetTag(asset_id=asset_id, tag_id=target.id))
    session.commit()
    return len(selected)


def _get_tag(session: Session, tenant_id: str, tag_id: str) -> Tag:
    row = session.scalar(select(Tag).where(Tag.id == tag_id, Tag.tenant_id == tenant_id))
    if row is None:
        raise LookupError("tag not found")
    return row
