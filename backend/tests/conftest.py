from __future__ import annotations

import os

os.environ.setdefault("CONFIG_ENCRYPTION_KEY", "test-only-encryption-key-32-characters-long")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from asset_library.api.deps import get_db_session
from asset_library.core.security import hash_api_key
from asset_library.db.models import ApiCredential, Base, Project, Tenant
from asset_library.domain.types import AuthContext
from asset_library.main import create_app


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False, autoflush=False)
    session = factory()
    tenant = Tenant(id="tenant-a", name="Tenant A")
    session.add(tenant)
    session.flush()
    project = Project(id="project-a", tenant_id=tenant.id, name="Project A")
    session.add(project)
    session.flush()
    session.add(
        ApiCredential(
            id="credential-a",
            project_id=project.id,
            key_hash=hash_api_key("test-admin-key"),
            role="admin",
        )
    )
    session.add(
        ApiCredential(
            id="credential-client",
            project_id=project.id,
            key_hash=hash_api_key("test-client-key"),
            role="client",
        )
    )
    session.commit()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.fixture
def context():
    return AuthContext("tenant-a", "project-a", "credential-a", "admin")


@pytest.fixture
def client(db):
    app = create_app()
    app.dependency_overrides[get_db_session] = lambda: db
    with TestClient(app) as client:
        yield client


@pytest.fixture
def admin_headers():
    return {"Authorization": "Bearer test-admin-key"}
