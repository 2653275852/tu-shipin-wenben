"""Isolated real-API browser fixture. No worker or external model is started."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
temporary = tempfile.TemporaryDirectory(prefix="asset-console-e2e-")
runtime = Path(temporary.name)
os.environ["DATABASE_URL"] = f"sqlite:///{(runtime / 'console.db').as_posix()}"
os.environ["CONFIG_ENCRYPTION_KEY"] = "browser-fixture-only-encryption-key-2026"

import uvicorn
from asset_library.bootstrap import _default_snapshot
from asset_library.core.security import hash_api_key
from asset_library.db.models import (
    ApiCredential,
    Asset,
    AssetTag,
    AssetVersion,
    Base,
    ContentTarget,
    ProcessingJob,
    Project,
    SystemConfigRevision,
    Tag,
    Tenant,
)
from asset_library.db.session import SessionLocal, engine
from asset_library.main import create_app


def seed() -> None:
    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        session.add(Tenant(id="e2e-tenant", name="E2E 测试租户"))
        session.flush()
        session.add(
            Project(id="e2e-project", tenant_id="e2e-tenant", name="E2E 临时测试项目")
        )
        session.flush()
        session.add_all(
            [
                ApiCredential(
                    id="e2e-admin",
                    project_id="e2e-project",
                    key_hash=hash_api_key("e2e-admin-key"),
                    role="admin",
                ),
                ApiCredential(
                    id="e2e-client",
                    project_id="e2e-project",
                    key_hash=hash_api_key("e2e-client-key"),
                    role="client",
                ),
            ]
        )
        snapshot = _default_snapshot()
        snapshot.update(
            upload_root=str(runtime / "uploads"),
            bge_m3_api_base_url="http://127.0.0.1:9",
            milvus_uri="http://127.0.0.1:9",
        )
        session.add(
            SystemConfigRevision(
                config_json=snapshot, created_by="e2e-admin", is_active=True
            )
        )
        session.add(
            Tag(
                id="e2e-text-tag",
                tenant_id="e2e-tenant",
                asset_type="text",
                name="测试文档",
            )
        )
        session.flush()
        for index, title in enumerate(["E2E 产品说明", "E2E 修订示例"]):
            asset_id = f"e2e-asset-{index}"
            version_id = f"e2e-version-{index}"
            file = runtime / "uploads" / "e2e-tenant" / f"sample-{index}.txt"
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text("这是明确标记的临时 E2E 测试内容。", encoding="utf-8")
            text = "测试产品的使用说明与安全提示。"
            parent = {
                "parent_id": f"e2e-parent-{index}",
                "text": text,
                "heading_path": "使用说明",
            }
            session.add(
                Asset(
                    id=asset_id,
                    tenant_id="e2e-tenant",
                    project_id="e2e-project",
                    asset_type="text",
                    title=title,
                    status="ready",
                    active_version_id=version_id,
                    original_name=f"sample-{index}.txt",
                    storage_key=f"e2e-tenant/sample-{index}.txt",
                    storage_root=str(runtime / "uploads"),
                    content_type="text/plain",
                    size_bytes=file.stat().st_size,
                )
            )
            session.flush()
            session.add(
                AssetVersion(
                    id=version_id,
                    asset_id=asset_id,
                    version_no=1,
                    status="ready",
                    content_json={"parents": [parent]},
                    metadata_json={},
                )
            )
            session.flush()
            session.add(AssetTag(asset_id=asset_id, tag_id="e2e-text-tag"))
            session.add(
                ContentTarget(
                    version_id=version_id,
                    target_id=f"e2e-target-{index}",
                    asset_type="text",
                    target_type="text_child",
                    text=text,
                    parent_id=parent["parent_id"],
                    child_id=f"e2e-child-{index}",
                    start_char=0,
                    end_char=len(text),
                    order_index=0,
                )
            )
            session.add(
                ProcessingJob(
                    version_id=version_id,
                    operation_type="ingest",
                    status="succeeded",
                    current_stage="published",
                    progress=1,
                    attempt_count=1,
                )
            )
        session.add(
            AssetVersion(
                id="e2e-failed-revision",
                asset_id="e2e-asset-1",
                version_no=2,
                status="failed",
                content_json={},
                metadata_json={},
            )
        )
        session.flush()
        session.add(
            ProcessingJob(
                version_id="e2e-failed-revision",
                operation_type="reindex",
                status="failed",
                current_stage="embedding",
                progress=0.5,
                attempt_count=4,
                last_error_json={
                    "code": "E2E_TEST_FAILURE",
                    "message": "Explicit test failure, prior version retained",
                },
            )
        )
        session.commit()


if __name__ == "__main__":
    seed()
    try:
        uvicorn.run(
            create_app(console_dist=ROOT / "frontend" / "dist"),
            host="127.0.0.1",
            port=8910,
        )
    finally:
        engine.dispose()
        temporary.cleanup()
