"""Opt-in smoke test against configured BGE-M3 and Milvus defaults."""

from __future__ import annotations

import os
import uuid
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from asset_library.api.deps import get_db_session
from asset_library.bootstrap import bootstrap
from asset_library.db.models import Base
from asset_library.db.session import make_engine
from asset_library.domain.types import AuthContext, RuntimeConfig
from asset_library.integrations.milvus_client import MilvusVectorClient
from asset_library.main import create_app
from asset_library.schemas.config import ConfigPatch
from asset_library.services.config_service import update_config
from asset_library.workers.runner import WorkerRunner


@pytest.mark.skipif(os.getenv("RUN_LIVE_TESTS") != "1", reason="requires real BGE-M3 and Milvus")
def test_remote_text_pipeline(tmp_path, monkeypatch):
    import asset_library.bootstrap as bootstrap_module
    import asset_library.workers.dispatch as dispatch_module
    import asset_library.workers.runner as runner_module

    engine = make_engine("sqlite:///" + (tmp_path / "live.db").as_posix())
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False, autoflush=False)
    monkeypatch.setattr(bootstrap_module, "SessionLocal", factory)
    monkeypatch.setattr(dispatch_module, "SessionLocal", factory)
    monkeypatch.setattr(runner_module, "SessionLocal", factory)
    raw_key = bootstrap()
    assert raw_key
    collection = "asset_smoke_" + uuid.uuid4().hex
    config = replace(RuntimeConfig(0), milvus_collection=collection)
    vectors = MilvusVectorClient(config)
    session = factory()
    try:
        from asset_library.core.security import verify_api_key

        context: AuthContext = verify_api_key(session, raw_key)
        update_config(
            session,
            context,
            ConfigPatch(
                values={
                    "milvus_collection": collection,
                    "upload_root": str(tmp_path / "uploads"),
                }
            ),
        )
        app = create_app()

        def get_session():
            with factory() as request_session:
                yield request_session

        app.dependency_overrides[get_db_session] = get_session
        headers = {"Authorization": f"Bearer {raw_key}"}
        with TestClient(app) as client:
            uploaded = client.post(
                "/v1/assets",
                headers=headers,
                data={"type": "text", "title": "烟雾测试"},
                files={
                    "file": (
                        "test.md",
                        "# 自动化测试\n\n蓝色海豚在晨光中跃出水面。\n\n# 管理\n\n测试记录由临时数据库保管。".encode(),
                        "text/markdown",
                    )
                },
            )
            assert uploaded.status_code == 202, uploaded.text
            asset_id = uploaded.json()["asset_id"]
            assert WorkerRunner().run_once()
            status = client.get(f"/v1/assets/{asset_id}/status", headers=headers).json()
            assert status["current_stage"] == "complete", status
            detail = client.get(f"/v1/assets/{asset_id}", headers=headers).json()
            assert detail["status"] == "ready", detail
            assert detail["title"] == "烟雾测试"
            found = client.post(
                "/v1/assets/search",
                headers=headers,
                json={"query": "海豚跃出水面", "filters": {"type": "text"}, "limit": 3},
            )
            assert found.status_code == 200, found.text
            assert any(item["asset_id"] == asset_id for item in found.json()["items"])
            parents = detail["content"]["parents"]
            parents[0]["text"] = "紫色蝴蝶停在花园中的白色花朵上。"
            revised = client.post(
                f"/v1/assets/{asset_id}/revisions", headers=headers, json={"parent_chunks": parents}
            )
            assert revised.status_code == 202, revised.text
            assert WorkerRunner().run_once()
            final = client.get(f"/v1/assets/{asset_id}", headers=headers).json()
            assert final["status"] == "ready", final
            assert final["version"] != detail["version"]
            found = client.post(
                "/v1/assets/search",
                headers=headers,
                json={"query": "蝴蝶花园", "filters": {"type": "text"}, "limit": 3},
            )
            assert found.status_code == 200, found.text
            assert any(item["version"] == final["version"] for item in found.json()["items"]), (
                found.text
            )
            filtered = client.post(
                "/v1/assets/search", headers=headers, json={"filters": {"type": "text"}}
            )
            assert filtered.status_code == 200, filtered.text
            download = client.post(f"/v1/assets/{asset_id}/download-url", headers=headers)
            assert download.status_code == 200, download.text
            assert client.get(download.json()["url"], headers=headers).status_code == 200
    finally:
        if vectors._client.has_collection(collection):
            vectors._client.drop_collection(collection)
        vectors.close()
        session.close()
        engine.dispose()
