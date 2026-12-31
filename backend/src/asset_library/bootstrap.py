from __future__ import annotations

from dataclasses import asdict

from sqlalchemy import select

from asset_library.core.security import generate_api_key, hash_api_key
from asset_library.db.models import (
    ApiCredential,
    Project,
    SystemConfig,
    SystemConfigRevision,
    Tenant,
)
from asset_library.db.session import SessionLocal
from asset_library.domain.types import RuntimeConfig


def _default_snapshot() -> dict[str, object]:
    values = asdict(RuntimeConfig(revision_id=0))
    values.pop("revision_id", None)
    if isinstance(values.get("retry_delays_s"), tuple):
        values["retry_delays_s"] = list(values["retry_delays_s"])
    return values


def bootstrap() -> str | None:
    session = SessionLocal()
    raw_key: str | None = None
    try:
        tenant = session.scalar(select(Tenant).where(Tenant.name == "Default tenant"))
        if tenant is None:
            tenant = Tenant(name="Default tenant")
            session.add(tenant)
            session.flush()

        project = session.scalar(
            select(Project).where(Project.tenant_id == tenant.id, Project.name == "Admin project")
        )
        if project is None:
            project = Project(tenant_id=tenant.id, name="Admin project", is_active=True)
            session.add(project)
            session.flush()

        credential = session.scalar(
            select(ApiCredential).where(
                ApiCredential.project_id == project.id,
                ApiCredential.role == "admin",
                ApiCredential.is_active.is_(True),
            )
        )
        if credential is None:
            raw_key = generate_api_key()
            credential = ApiCredential(
                project_id=project.id,
                key_hash=hash_api_key(raw_key),
                role="admin",
                is_active=True,
            )
            session.add(credential)
            session.flush()

        revision = session.scalar(
            select(SystemConfigRevision).where(SystemConfigRevision.is_active.is_(True))
        )
        if revision is None:
            snapshot = _default_snapshot()
            revision = SystemConfigRevision(
                config_json=snapshot,
                created_by=credential.id,
                is_active=True,
            )
            session.add(revision)
            for key, value in snapshot.items():
                session.add(
                    SystemConfig(
                        key=key,
                        value_json=value,
                        is_secret=key
                        in {
                            "milvus_token",
                            "vision_api_key",
                            "asr_api_key",
                            "audio_analysis_api_key",
                        },
                    )
                )
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
    return raw_key


def main() -> int:
    key = bootstrap()
    if key:
        print("Initial admin API key. It is shown only once:")
        print(key)
    else:
        print("Bootstrap is already complete. No new API key was created.")
    return 0
