from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from asset_library.api.deps import get_auth_context, get_db_session
from asset_library.domain.types import AuthContext
from asset_library.schemas.assets import SearchRequest, SearchResponse
from asset_library.services.config_service import get_active_config
from asset_library.services.search_service import SearchService

router = APIRouter(prefix="/v1/assets", tags=["search"])


@router.post("/search", response_model=SearchResponse)
def search_assets(
    payload: SearchRequest,
    context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_db_session),
) -> SearchResponse:
    try:
        config = get_active_config(session)
        service = SearchService(config)
        try:
            return service.search(session, context, payload.query, payload.filters, payload.limit)
        finally:
            service.close()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
