from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from asset_library.api.deps import get_auth_context, get_db_session, require_admin
from asset_library.domain.types import AuthContext
from asset_library.schemas.assets import AssetType
from asset_library.schemas.console import (
    AdminTagView,
    AssetPage,
    IdentityView,
    JobPage,
    Overview,
    VersionView,
)
from asset_library.services import console_service

router = APIRouter(prefix="/v1", tags=["console"])


@router.get("/me", response_model=IdentityView)
def get_me(
    context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_db_session),
) -> IdentityView:
    return console_service.get_identity(session, context)


@router.get("/assets", response_model=AssetPage)
def get_assets(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    type: AssetType | None = None,
    status: Literal["ready", "processing", "failed"] | None = None,
    q: str | None = Query(default=None, max_length=500),
    tag_id: str | None = None,
    context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_db_session),
) -> AssetPage:
    return console_service.list_assets(
        session,
        context,
        page=page,
        page_size=page_size,
        asset_type=type,
        status=status,
        q=q,
        tag_id=tag_id,
    )


@router.get("/jobs", response_model=JobPage)
def get_jobs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    type: AssetType | None = None,
    status: Literal["queued", "running", "retry_wait", "failed", "succeeded"] | None = None,
    asset_id: str | None = None,
    context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_db_session),
) -> JobPage:
    return console_service.list_jobs(
        session,
        context,
        page=page,
        page_size=page_size,
        asset_type=type,
        status=status,
        asset_id=asset_id,
    )


@router.get("/overview", response_model=Overview)
def get_overview(
    context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_db_session),
) -> Overview:
    return console_service.get_overview(session, context)


@router.get("/admin/tags", response_model=list[AdminTagView])
def get_admin_tags(
    type: AssetType | None = None,
    context: AuthContext = Depends(require_admin),
    session: Session = Depends(get_db_session),
) -> list[AdminTagView]:
    return console_service.list_admin_tags(session, context, type)


@router.get("/assets/{asset_id}/versions", response_model=list[VersionView])
def get_versions(
    asset_id: str,
    context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_db_session),
) -> list[VersionView]:
    try:
        return console_service.list_versions(session, context, asset_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
