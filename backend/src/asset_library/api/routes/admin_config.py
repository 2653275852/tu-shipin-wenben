from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from asset_library.api.deps import get_auth_context, get_db_session
from asset_library.domain.types import AuthContext
from asset_library.schemas.config import ConfigPatch, ConfigView
from asset_library.services.config_service import get_config_view, update_config

router = APIRouter(prefix="/v1/admin/config", tags=["admin-config"])


@router.get("", response_model=ConfigView)
def read_config(
    session: Session = Depends(get_db_session),
    actor: AuthContext = Depends(get_auth_context),
) -> ConfigView:
    if not actor.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="admin credential required"
        )
    return get_config_view(session)


@router.patch("", response_model=ConfigView)
def patch_config(
    payload: ConfigPatch,
    session: Session = Depends(get_db_session),
    actor: AuthContext = Depends(get_auth_context),
) -> ConfigView:
    try:
        return update_config(session, actor, payload)
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
