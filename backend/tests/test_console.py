from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from asset_library.db.models import (
    Asset,
    AssetTag,
    AssetVersion,
    ProcessingJob,
    Project,
    Tag,
    Tenant,
    VoiceAuthorization,
)
from asset_library.main import create_app


def add_asset(
    db,
    asset_id,
    *,
    kind="text",
    status="ready",
    metadata=None,
    project="project-a",
    tenant="tenant-a",
    active=True,
    version_no=1,
):
    now = datetime.now(UTC)
    asset = Asset(
        id=asset_id,
        tenant_id=tenant,
        project_id=project,
        asset_type=kind,
        title=f"Title {asset_id}",
        status=status,
        active_version_id=f"{asset_id}-v{version_no}" if active else None,
        original_name=f"{asset_id}.txt",
        storage_key=f"{tenant}/{asset_id}.txt",
        content_type="text/plain",
        size_bytes=15,
        created_at=now,
        updated_at=now,
    )
    db.add(asset)
    db.flush()
    version = AssetVersion(
        id=f"{asset_id}-v{version_no}",
        asset_id=asset_id,
        version_no=version_no,
        status="ready" if active else "staging",
        metadata_json=metadata or {},
    )
    db.add(version)
    db.flush()
    db.add(
        ProcessingJob(
            id=f"{asset_id}-job{version_no}",
            version_id=version.id,
            status="succeeded" if active else "queued",
            progress=1 if active else 0,
            current_stage="published" if active else "queued",
        )
    )
    db.commit()
    return asset, version


def test_identity_and_admin_tag_permission(client, db, admin_headers):
    assert client.get("/v1/me").status_code == 401
    identity = client.get("/v1/me", headers=admin_headers).json()
    assert identity == {
        "tenant_id": "tenant-a",
        "tenant_name": "Tenant A",
        "project_id": "project-a",
        "project_name": "Project A",
        "credential_id": "credential-a",
        "role": "admin",
        "is_admin": True,
    }
    db.add_all(
        [
            Tag(id="active", tenant_id="tenant-a", asset_type="text", name="Enabled"),
            Tag(
                id="disabled",
                tenant_id="tenant-a",
                asset_type="text",
                name="Disabled",
                is_active=False,
            ),
            Tag(id="image-tag", tenant_id="tenant-a", asset_type="image", name="Image"),
        ]
    )
    db.commit()
    response = client.get("/v1/admin/tags?type=text", headers=admin_headers)
    assert {tag["tag_id"] for tag in response.json()} == {"active", "disabled"}
    client_headers = {"Authorization": "Bearer test-client-key"}
    assert client.get("/v1/admin/tags", headers=client_headers).status_code == 403
    assert client.get("/v1/me", headers=client_headers).json()["is_admin"] is False
    assert client.get("/v1/admin/tags?type=invalid", headers=admin_headers).status_code == 422


def test_lists_and_overview_are_scoped(client, db, admin_headers):
    db.add(Tenant(id="tenant-b", name="Other tenant"))
    db.flush()
    db.add_all(
        [
            Project(id="project-b", tenant_id="tenant-a", name="Other project"),
            Project(id="project-c", tenant_id="tenant-b", name="Other tenant project"),
        ]
    )
    db.commit()
    add_asset(db, "visible")
    add_asset(db, "processing", status="processing", active=False)
    add_asset(db, "project-hidden", project="project-b")
    add_asset(db, "tenant-hidden", project="project-c", tenant="tenant-b")
    assets = client.get("/v1/assets", headers=admin_headers).json()
    assert assets["total"] == 2
    assert {row["asset_id"] for row in assets["items"]} == {"visible", "processing"}
    assert assets["items"][0]["latest_job"]["is_latest"] is True
    jobs = client.get("/v1/jobs", headers=admin_headers).json()
    assert jobs["total"] == 2
    assert {row["asset_id"] for row in jobs["items"]} == {"visible", "processing"}
    overview = client.get("/v1/overview", headers=admin_headers).json()
    assert overview["total_assets"] == 2
    assert overview["ready_assets"] == 1
    assert overview["processing_assets"] == 1
    assert overview["total_bytes"] == 30
    assert overview["by_type"] == {"text": 2, "audio": 0, "video": 0, "image": 0}
    assert (
        client.get("/v1/assets/project-hidden/versions", headers=admin_headers).status_code == 404
    )
    assert (
        client.get("/v1/jobs?asset_id=project-hidden", headers=admin_headers).json()["total"] == 0
    )


def test_stable_paging_and_literal_title_filter(client, db, admin_headers):
    for index in range(5):
        add_asset(db, f"item-{index}", kind="image" if index == 4 else "text")
    timestamp = datetime(2026, 1, 1, tzinfo=UTC)
    for asset in db.query(Asset).all():
        asset.created_at = timestamp
    db.get(Asset, "item-1").title = "100% matching_name"
    db.add(Tag(id="tag-one", tenant_id="tenant-a", asset_type="text", name="Selected"))
    db.flush()
    db.add(AssetTag(asset_id="item-1", tag_id="tag-one"))
    db.commit()
    first = client.get("/v1/assets?page_size=2", headers=admin_headers).json()
    second = client.get("/v1/assets?page_size=2&page=2", headers=admin_headers).json()
    assert first["total"] == second["total"] == 5
    assert [row["asset_id"] for row in first["items"]] == ["item-4", "item-3"]
    assert [row["asset_id"] for row in second["items"]] == ["item-2", "item-1"]
    filtered = client.get(
        "/v1/assets", params={"q": "%", "tag_id": "tag-one", "type": "text"}, headers=admin_headers
    ).json()
    assert [row["asset_id"] for row in filtered["items"]] == ["item-1"]
    for query in ("page=0", "page_size=101", "type=invalid", "status=unknown"):
        assert client.get(f"/v1/assets?{query}", headers=admin_headers).status_code == 422
    for query in ("page=0", "page_size=0", "status=unknown"):
        assert client.get(f"/v1/jobs?{query}", headers=admin_headers).status_code == 422


def test_revoked_expired_missing_clone_authorization_hidden_everywhere(client, db, admin_headers):
    for reference, active, expires in (
        ("valid", True, None),
        ("revoked", False, None),
        ("expired", True, datetime.now(UTC) - timedelta(days=1)),
    ):
        db.add(
            VoiceAuthorization(
                tenant_id="tenant-a",
                project_id="project-a",
                reference=reference,
                evidence_reference="evidence",
                is_active=active,
                expires_at=expires,
            )
        )
    db.commit()
    for reference in ("valid", "revoked", "expired", "missing"):
        add_asset(
            db,
            reference,
            kind="audio",
            metadata={"audio_kind": "clone", "authorization_ref": reference},
        )
    add_asset(
        db,
        "pending-revoked",
        kind="audio",
        active=False,
        metadata={"audio_kind": "clone", "authorization_ref": "revoked"},
    )
    add_asset(db, "ordinary", kind="audio", metadata={"audio_kind": "other"})
    for endpoint in ("assets", "jobs"):
        data = client.get(f"/v1/{endpoint}", headers=admin_headers).json()
        assert data["total"] == 2
        assert {row["asset_id"] for row in data["items"]} == {"valid", "ordinary"}
    overview = client.get("/v1/overview", headers=admin_headers).json()
    assert overview["total_assets"] == overview["ready_assets"] == 2
    assert overview["total_bytes"] == 30
    assert client.get("/v1/assets/revoked/versions", headers=admin_headers).status_code == 403
    assert client.get("/v1/jobs?asset_id=revoked", headers=admin_headers).json()["total"] == 0


def test_historical_revoked_audio_version_not_leaked(client, db, admin_headers):
    asset, _ = add_asset(db, "audio", kind="audio", metadata={"audio_kind": "other"}, version_no=2)
    db.add(
        AssetVersion(
            id="audio-v1",
            asset_id=asset.id,
            version_no=1,
            status="superseded",
            metadata_json={"audio_kind": "clone", "authorization_ref": "revoked"},
        )
    )
    db.flush()
    db.add(ProcessingJob(id="audio-job1", version_id="audio-v1", status="succeeded"))
    db.commit()
    versions = client.get("/v1/assets/audio/versions", headers=admin_headers).json()
    assert [row["version_id"] for row in versions] == ["audio-v2"]
    assert versions[0]["is_active"] is True
    jobs = client.get("/v1/jobs?asset_id=audio", headers=admin_headers).json()
    assert jobs["total"] == 1
    assert jobs["items"][0]["version_id"] == "audio-v2"


def test_versions_and_latest_status_differ_from_usable_version(client, db, admin_headers):
    # The worker restores ready on the asset when a failed revision has a usable old version.
    asset, _ = add_asset(db, "revision", status="ready")
    db.add(AssetVersion(id="revision-v2", asset_id=asset.id, version_no=2, status="failed"))
    db.flush()
    db.add(
        ProcessingJob(
            id="revision-job2",
            version_id="revision-v2",
            status="failed",
            last_error_json={"message": "temporary unavailable"},
        )
    )
    db.commit()
    row = client.get("/v1/assets", headers=admin_headers).json()["items"][0]
    assert row["status"] == "failed"
    assert row["active_version_id"] == "revision-v1"
    assert row["latest_job"]["version_no"] == 2
    assert row["latest_job"]["status"] == "failed"
    failed = client.get("/v1/assets?status=failed", headers=admin_headers).json()
    assert failed["total"] == 1
    assert failed["items"][0]["asset_id"] == "revision"
    assert client.get("/v1/assets?status=ready", headers=admin_headers).json()["total"] == 0
    # Existing public status semantics continue to advertise the usable published version.
    assert (
        client.get("/v1/assets/revision/status", headers=admin_headers).json()["status"] == "ready"
    )
    jobs = client.get("/v1/jobs", headers=admin_headers).json()["items"]
    assert {row["version_no"]: row["is_latest"] for row in jobs} == {1: False, 2: True}
    versions = client.get("/v1/assets/revision/versions", headers=admin_headers).json()
    assert [row["version_no"] for row in versions] == [2, 1]
    overview = client.get("/v1/overview", headers=admin_headers).json()
    assert overview["ready_assets"] == overview["failed_assets"] == 1


def test_management_status_uses_latest_visible_job_and_no_job_fallback(client, db, admin_headers):
    for status in ("queued", "running", "retry_wait", "failed", "succeeded"):
        asset, version = add_asset(db, status, status="ready")
        db.get(ProcessingJob, f"{asset.id}-job1").status = status
    asset, _ = add_asset(db, "no-job", status="failed", active=False)
    db.delete(db.get(ProcessingJob, "no-job-job1"))
    audio, _ = add_asset(db, "audio", kind="audio", metadata={"audio_kind": "other"})
    audio.status = "processing"
    db.add(
        AssetVersion(
            id="hidden-revision",
            asset_id=audio.id,
            version_no=2,
            status="failed",
            metadata_json={"audio_kind": "clone", "authorization_ref": "missing"},
        )
    )
    db.flush()
    db.add(
        ProcessingJob(
            id="hidden-job",
            version_id="hidden-revision",
            status="failed",
            last_error_json={"message": "restricted information"},
        )
    )
    db.commit()
    data = client.get("/v1/assets", headers=admin_headers).json()
    rows = {row["asset_id"]: row for row in data["items"]}
    assert {key: rows[key]["status"] for key in ("queued", "running", "retry_wait")} == {
        "queued": "processing",
        "running": "processing",
        "retry_wait": "processing",
    }
    assert rows["failed"]["status"] == rows["no-job"]["status"] == "failed"
    assert rows["succeeded"]["status"] == rows["audio"]["status"] == "ready"
    assert rows["no-job"]["latest_job"] is None
    assert rows["audio"]["latest_job"]["job_id"] == "audio-job1"
    assert "hidden-job" not in str(data)
    assert "restricted information" not in str(data)
    for status, expected in (("processing", 3), ("failed", 2), ("ready", 2)):
        response = client.get(f"/v1/assets?status={status}", headers=admin_headers).json()
        assert response["total"] == expected
        assert all(row["status"] == status for row in response["items"])
    overview = client.get("/v1/overview", headers=admin_headers).json()
    assert overview["processing_assets"] == 3
    assert overview["failed_assets"] == 2
    assert overview["ready_assets"] == 6


def test_console_static_routes_and_missing_files(tmp_path):
    (tmp_path / "index.html").write_text("<html>Console</html>", encoding="utf-8")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("console.log('app')", encoding="utf-8")
    with TestClient(create_app(console_dist=tmp_path)) as console_client:
        assert "Console" in console_client.get("/console/").text
        assert "Console" in console_client.get("/console/assets/library").text
        assert console_client.get("/console/assets/app.js").status_code == 200
        assert console_client.get("/console/assets/missing.js").status_code == 404
        assert console_client.get("/health").status_code == 200
        assert console_client.get("/v1/me").status_code == 401
    with TestClient(create_app(console_dist=tmp_path / "not-built")) as console_client:
        assert console_client.get("/console/").status_code == 503
