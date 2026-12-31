from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from asset_library.api.deps import get_auth_context, get_db_session, require_admin
from asset_library.domain.types import AuthContext
from asset_library.schemas.assets import (
    TagCreate,
    TagMoveRequest,
    TagMoveResponse,
    TagPatch,
    TagView,
)
from asset_library.services.tag_service import create_tag, list_tags, move_assets, update_tag

router = APIRouter(tags=["tags"])
admin_router = APIRouter(prefix="/v1/admin/tags", tags=["tag administration"])


@router.get("/v1/tags", response_model=list[TagView])
def get_tags(
    type: str,
    context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_db_session),
) -> list[TagView]:
    if type not in {"video", "image", "audio", "text"}:
        raise HTTPException(status_code=422, detail="invalid asset type")
    return [
        TagView(tag_id=row.id, name=row.name, parent_tag_id=row.parent_id)
        for row in list_tags(session, context, type)
    ]


@admin_router.post("", response_model=TagView, status_code=201)
def add_tag(
    payload: TagCreate,
    context: AuthContext = Depends(require_admin),
    session: Session = Depends(get_db_session),
) -> TagView:
    try:
        row = create_tag(session, context, payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return TagView(tag_id=row.id, name=row.name, parent_tag_id=row.parent_id)


@admin_router.patch("/{tag_id}", response_model=TagView)
def patch_tag(
    tag_id: str,
    payload: TagPatch,
    context: AuthContext = Depends(require_admin),
    session: Session = Depends(get_db_session),
) -> TagView:
    try:
        row = update_tag(session, context, tag_id, payload)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return TagView(tag_id=row.id, name=row.name, parent_tag_id=row.parent_id)


@admin_router.post("/move", response_model=TagMoveResponse)
def move_tag_assets(
    payload: TagMoveRequest,
    context: AuthContext = Depends(require_admin),
    session: Session = Depends(get_db_session),
) -> TagMoveResponse:
    try:
        return TagMoveResponse(moved=move_assets(session, context, payload))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
