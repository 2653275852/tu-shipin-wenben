from __future__ import annotations

import base64
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import select
from sqlalchemy.orm import Session

from asset_library.core.config import DatabaseSettings, get_settings
from asset_library.core.security import decrypt_secret, hash_api_key
from asset_library.db.models import (
    ApiCredential,
    Asset,
    Base,
    Project,
    SystemConfigRevision,
    Tenant,
)
from asset_library.db.session import make_engine
from asset_library.domain.types import AuthContext
from asset_library.schemas.config import ConfigPatch
from asset_library.services.config_service import get_active_config, get_config_view, update_config


class ConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self.env = patch.dict(
            os.environ, {"CONFIG_ENCRYPTION_KEY": base64.urlsafe_b64encode(b"a" * 32).decode()}
        )
        self.env.start()
        get_settings.cache_clear()
        self.engine = make_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine, expire_on_commit=False)
        self.session.add(Tenant(id="tenant", name="Test"))
        self.session.flush()
        self.session.add(Project(id="project", tenant_id="tenant", name="Test"))
        self.session.flush()
        self.session.add(
            ApiCredential(
                id="credential", project_id="project", key_hash=hash_api_key("test"), role="admin"
            )
        )
        self.session.commit()
        self.actor = AuthContext("tenant", "project", "credential", "admin")

    def tearDown(self) -> None:
        self.session.close()
        self.engine.dispose()
        self.env.stop()
        get_settings.cache_clear()

    def test_database_url_reads_dotenv_without_master_key(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text("DATABASE_URL=sqlite:///custom.db\n", encoding="utf-8")
            with patch.dict(os.environ, {}, clear=True):
                settings = DatabaseSettings(_env_file=path)
                self.assertEqual(settings.database_url, "sqlite:///custom.db")

    def test_secrets_encrypted_and_absent_from_config_view(self) -> None:
        update_config(
            self.session, self.actor, ConfigPatch(values={"vision_api_key": "private-provider-key"})
        )
        revision = self.session.scalar(
            select(SystemConfigRevision).where(SystemConfigRevision.is_active.is_(True))
        )
        stored = revision.config_json["vision_api_key"]
        self.assertTrue(stored.startswith("aesgcm:"))
        self.assertNotIn("private-provider-key", str(revision.config_json))
        self.assertEqual(decrypt_secret(stored), "private-provider-key")
        self.assertEqual(get_active_config(self.session).vision_api_key, "private-provider-key")
        view = get_config_view(self.session)
        self.assertNotIn("vision_api_key", view.values)
        self.assertTrue(view.secret_configured["vision_api_key"])

    def test_effective_config_rejects_invalid_combinations(self) -> None:
        for values in (
            {"worker_heartbeat_s": 120},
            {"child_chunk_chars": 4000},
            {"chunk_overlap_chars": 1200},
            {"retry_delays_s": []},
            {"retry_delays_s": [True]},
            {"vision_timeout_s": float("nan")},
            {"bge_m3_api_base_url": "http://"},
            {"vision_api_base_url": "https://user:password@example.com"},
            {"milvus_uri": "local.db"},
            {"audio_analysis_path": "https://other.example/endpoint"},
        ):
            with self.subTest(values=values), self.assertRaises(ValueError):
                update_config(self.session, self.actor, ConfigPatch(values=values))
            self.session.rollback()

    def test_vector_config_cannot_silently_invalidate_existing_assets(self) -> None:
        self.session.add(
            Asset(
                id="asset",
                tenant_id="tenant",
                project_id="project",
                asset_type="text",
                original_name="a.txt",
                storage_key="a.txt",
                size_bytes=1,
            )
        )
        self.session.commit()
        with self.assertRaisesRegex(ValueError, "vector migration"):
            update_config(self.session, self.actor, ConfigPatch(values={"dense_dimension": 768}))

    def test_non_admin_cannot_edit_config(self) -> None:
        actor = AuthContext("tenant", "project", "credential", "client")
        with self.assertRaises(PermissionError):
            update_config(self.session, actor, ConfigPatch(values={"api_port": 8010}))


if __name__ == "__main__":
    unittest.main()
