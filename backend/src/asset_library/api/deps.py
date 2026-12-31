from __future__ import annotations

from collections.abc import Generator

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from asset_library.core.security import verify_api_key
from asset_library.db.session import SessionLocal
from asset_library.domain.types import AuthContext


def get_db_session() -> Generator[Session, None, None]:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def get_auth_context(
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_db_session),
) -> AuthContext:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Bearer API key required"
        )
    raw_key = authorization.removeprefix("Bearer ").strip()
    try:
        return verify_api_key(session, raw_key)
    except (ValueError, LookupError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key"
        ) from exc


def require_admin(context: AuthContext = Depends(get_auth_context)) -> AuthContext:
    if not context.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Administrator key required"
        )
    return context
