from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from asset_library.api.deps import get_db_session, require_admin
from asset_library.db.models import VoiceAuthorization
from asset_library.domain.types import AuthContext

router = APIRouter(prefix="/v1/admin/voice-authorizations", tags=["voice authorizations"])


class AuthorizationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reference: str = Field(min_length=1, max_length=200)
    evidence_reference: str = Field(min_length=1, max_length=1024)
    expires_at: datetime | None = None

    @field_validator("expires_at")
    @classmethod
    def validate_expiry(cls, value: datetime | None) -> datetime | None:
        if value is not None:
            if value.tzinfo is None:
                raise ValueError("expires_at must include a timezone")
            if value <= datetime.now(UTC):
                raise ValueError("expires_at must be in the future")
        return value


def _view(row: VoiceAuthorization) -> dict:
    return {
        "id": row.id,
        "reference": row.reference,
        "evidence_reference": row.evidence_reference,
        "is_active": row.is_active,
        "expires_at": row.expires_at,
    }


@router.get("")
def list_authorizations(
    context: AuthContext = Depends(require_admin),
    session: Session = Depends(get_db_session),
) -> list[dict]:
    rows = session.scalars(
        select(VoiceAuthorization)
        .where(
            VoiceAuthorization.tenant_id == context.tenant_id,
            VoiceAuthorization.project_id == context.project_id,
        )
        .order_by(VoiceAuthorization.created_at.desc())
    ).all()
    return [_view(row) for row in rows]


@router.post("", status_code=201)
def create_authorization(
    payload: AuthorizationCreate,
    context: AuthContext = Depends(require_admin),
    session: Session = Depends(get_db_session),
) -> dict:
    row = VoiceAuthorization(
        tenant_id=context.tenant_id,
        project_id=context.project_id,
        reference=payload.reference,
        evidence_reference=payload.evidence_reference,
        expires_at=payload.expires_at,
        is_active=True,
    )
    session.add(row)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(
            status_code=409, detail="authorization reference already exists"
        ) from exc
    return _view(row)


@router.delete("/{authorization_id}", status_code=204)
def revoke_authorization(
    authorization_id: str,
    context: AuthContext = Depends(require_admin),
    session: Session = Depends(get_db_session),
) -> None:
    row = session.scalar(
        select(VoiceAuthorization).where(
            VoiceAuthorization.id == authorization_id,
            VoiceAuthorization.tenant_id == context.tenant_id,
            VoiceAuthorization.project_id == context.project_id,
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="authorization not found")
    row.is_active = False
    session.commit()
