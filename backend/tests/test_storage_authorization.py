from __future__ import annotations

import asyncio
import io
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import UploadFile

from asset_library.db.models import VoiceAuthorization
from asset_library.domain.types import AuthContext, RuntimeConfig
from asset_library.services.authorization_service import validate_clone_authorization
from asset_library.storage.local_files import LocalFileStorage


def test_storage_preserves_extension_and_root(tmp_path):
    storage = LocalFileStorage(RuntimeConfig(0, upload_root=str(tmp_path)))
    upload = UploadFile(file=io.BytesIO("这是文本。".encode()), filename="../说明.md")
    stored = asyncio.run(storage.save_upload(upload, "tenant-a"))
    assert stored.storage_key.endswith(".md")
    assert stored.original_name == "说明.md"
    assert storage.resolve(stored.storage_key).read_text(encoding="utf-8") == "这是文本。"
    moved = LocalFileStorage(RuntimeConfig(0, upload_root=str(tmp_path / "new")))
    assert moved.resolve(stored.storage_key, root=stored.storage_root).is_file()
    with pytest.raises(ValueError):
        storage.resolve("../../outside.txt")


def test_empty_or_oversized_upload_cleans_temporary_files(tmp_path):
    storage = LocalFileStorage(RuntimeConfig(0, upload_root=str(tmp_path), max_upload_bytes=2))
    for contents in (b"", b"too big"):
        upload = UploadFile(file=io.BytesIO(contents), filename="bad.txt")
        with pytest.raises(ValueError):
            asyncio.run(storage.save_upload(upload, "tenant-a"))
    assert list((tmp_path / "tenant-a").iterdir()) == []


def test_clone_authorization_scope_expiry_and_revocation(db, context):
    fields = {"audio_kind": "clone", "authorization_ref": "consent-001"}
    with pytest.raises(PermissionError):
        validate_clone_authorization(db, context, fields)
    grant = VoiceAuthorization(
        tenant_id=context.tenant_id,
        project_id=context.project_id,
        reference="consent-001",
        evidence_reference="consent/document/001",
        expires_at=datetime.now(UTC) + timedelta(days=1),
        is_active=True,
    )
    db.add(grant)
    db.commit()
    validate_clone_authorization(db, context, fields)
    other = AuthContext(context.tenant_id, "other-project", context.credential_id, "admin")
    with pytest.raises(PermissionError):
        validate_clone_authorization(db, other, fields)
    grant.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    with pytest.raises(PermissionError):
        validate_clone_authorization(db, context, fields)
    grant.expires_at = None
    grant.is_active = False
    db.commit()
    with pytest.raises(PermissionError):
        validate_clone_authorization(db, context, fields)


def test_admin_and_voice_authorization_routes(client, admin_headers):
    assert client.get("/health").status_code == 200
    assert client.get("/v1/tags?type=text").status_code == 401
    assert (
        client.get(
            "/v1/admin/config", headers={"Authorization": "Bearer test-client-key"}
        ).status_code
        == 403
    )
    created = client.post(
        "/v1/admin/voice-authorizations",
        headers=admin_headers,
        json={"reference": "signed-01", "evidence_reference": "consent-system/01"},
    )
    assert created.status_code == 201, created.text
    assert (
        client.post(
            "/v1/admin/voice-authorizations",
            headers=admin_headers,
            json={"reference": "signed-01", "evidence_reference": "consent-system/01"},
        ).status_code
        == 409
    )
    rows = client.get("/v1/admin/voice-authorizations", headers=admin_headers).json()
    assert len(rows) == 1
    assert (
        client.delete(
            f"/v1/admin/voice-authorizations/{rows[0]['id']}", headers=admin_headers
        ).status_code
        == 204
    )
    assert (
        client.get("/v1/admin/voice-authorizations", headers=admin_headers).json()[0]["is_active"]
        is False
    )


def test_tag_validation(client, admin_headers):
    assert (
        client.post(
            "/v1/admin/tags", headers=admin_headers, json={"type": "text", "name": "   "}
        ).status_code
        == 422
    )

    created = client.post(
        "/v1/admin/tags", headers=admin_headers, json={"type": "text", "name": "知识库"}
    )
    assert created.status_code == 201, created.text
    tag_id = created.json()["tag_id"]
    assert (
        client.patch(
            f"/v1/admin/tags/{tag_id}", headers=admin_headers, json={"name": "  "}
        ).status_code
        == 422
    )
    assert (
        client.patch(
            f"/v1/admin/tags/{tag_id}", headers=admin_headers, json={"is_active": False}
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/v1/admin/tags",
            headers=admin_headers,
            json={"type": "text", "name": "child", "parent_tag_id": tag_id},
        ).status_code
        == 422
    )


def test_clone_metadata_cannot_disable_consent_checks(db, context):
    from asset_library.db.models import Asset, AssetVersion
    from asset_library.schemas.assets import AssetMetadataPatch, AssetRevisionCreate
    from asset_library.services.asset_service import create_revision, patch_metadata

    db.add(
        VoiceAuthorization(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            reference="consent-001",
            evidence_reference="consent/document/001",
            is_active=True,
        )
    )
    asset = Asset(
        id="clone-asset",
        tenant_id=context.tenant_id,
        project_id=context.project_id,
        asset_type="audio",
        status="ready",
        active_version_id="clone-v1",
        original_name="voice.wav",
        storage_key="tenant-a/voice.wav",
        size_bytes=10,
    )
    db.add(asset)
    db.flush()
    db.add(
        AssetVersion(
            id="clone-v1",
            asset_id=asset.id,
            version_no=1,
            status="ready",
            metadata_json={
                "audio_kind": "clone",
                "voice_gender": "female",
                "authorization_ref": "consent-001",
            },
            content_json={},
        )
    )
    db.commit()
    client = AuthContext(context.tenant_id, context.project_id, context.credential_id, "client")
    for caller in (context, client):
        with pytest.raises(PermissionError):
            patch_metadata(
                db, caller, asset.id, AssetMetadataPatch(audio_kind="other", authorization_ref=None)
            )
        with pytest.raises(PermissionError):
            create_revision(
                db,
                caller,
                RuntimeConfig(0),
                asset.id,
                AssetRevisionCreate(fields={"audio_kind": "other", "authorization_ref": None}),
            )
