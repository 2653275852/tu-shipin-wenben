import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from asset_library.db.models import Asset, AssetVersion, Base, ContentTarget, ProcessingJob
from asset_library.domain.types import AuthContext, RuntimeConfig
from asset_library.schemas.assets import AssetMetadataPatch, AssetRevisionCreate, SearchFilters
from asset_library.services.asset_service import (
    AssetConflictError,
    create_revision,
    get_asset_detail,
    get_status,
    patch_metadata,
    retry_asset,
)
from asset_library.services.search_service import SearchService


class AssetServiceTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine, expire_on_commit=False)
        self.context = AuthContext("tenant", "project", "key", "admin")
        self.config = RuntimeConfig(revision_id=0)

    def tearDown(self):
        self.session.close()
        self.engine.dispose()

    def ready(self, kind="image", content=None, metadata=None):
        now = datetime.now(UTC)
        asset = Asset(
            id="asset",
            tenant_id="tenant",
            project_id="project",
            asset_type=kind,
            title="Example",
            status="ready",
            active_version_id="v1",
            original_name="x.png",
            storage_key="tenant/x.png",
            size_bytes=1,
            created_at=now,
            updated_at=now,
        )
        version = AssetVersion(
            id="v1",
            asset_id="asset",
            version_no=1,
            status="ready",
            content_json=content or {},
            metadata_json=metadata or {},
        )
        self.session.add_all([asset, version])
        self.session.commit()
        return asset, version

    def add_target(self, kind="image", text="old", target_type="image_summary", **kwargs):
        row = ContentTarget(
            version_id="v1",
            target_id="target",
            asset_type=kind,
            target_type=target_type,
            text=text,
            order_index=0,
            metadata_json={},
            **kwargs,
        )
        self.session.add(row)
        self.session.commit()
        return row

    def test_image_description_edit_reembeds_combined_ocr(self):
        self.ready(content={"description": "old", "visible_text": "sign"})
        self.add_target(text="old\nsign")
        result = create_revision(
            self.session, self.context, self.config, "asset", AssetRevisionCreate(description="new")
        )
        row = self.session.scalar(
            select(ContentTarget).where(ContentTarget.version_id == result.version_id)
        )
        job = self.session.get(ProcessingJob, result.job_id)
        self.assertEqual(row.text, "new\nsign")
        self.assertEqual(job.checkpoint_json["changed_target_ids"], ["target"])
        self.assertEqual(self.session.get(Asset, "asset").active_version_id, "v1")
        with self.assertRaises(AssetConflictError):
            create_revision(
                self.session,
                self.context,
                self.config,
                "asset",
                AssetRevisionCreate(description="again"),
            )

    def test_transcript_edit_preserves_timing_and_marks_changed(self):
        self.ready(
            "audio",
            {"transcript_segments": [{"start_ms": 0, "end_ms": 1000, "text": "old"}]},
            {"audio_kind": "other"},
        )
        self.add_target("audio", "old", "audio_transcript_segment", start_ms=0, end_ms=1000)
        result = create_revision(
            self.session,
            self.context,
            self.config,
            "asset",
            AssetRevisionCreate(
                transcript_segments=[{"start_ms": 20, "end_ms": 900, "text": "new"}]
            ),
        )
        row = self.session.scalar(
            select(ContentTarget).where(ContentTarget.version_id == result.version_id)
        )
        self.assertEqual(
            (row.target_id, row.text, row.start_ms, row.end_ms), ("target", "new", 20, 900)
        )

    def test_invalid_span_rejected_before_version_creation(self):
        self.ready("video", {"summary": "old"})
        with self.assertRaises(ValueError):
            create_revision(
                self.session,
                self.context,
                self.config,
                "asset",
                AssetRevisionCreate(
                    video_segments=[{"start_ms": 100, "end_ms": 20, "text": "invalid"}]
                ),
            )
        self.assertEqual(self.session.get(Asset, "asset").status, "ready")

    def test_cross_type_and_empty_target_changes_rejected(self):
        self.ready()
        self.add_target()
        for patch_data in (
            {"summary": "wrong type"},
            {"target_updates": {"target": " "}},
            {"replacement_targets": [{"text": "abc", "target_type": "video_summary"}]},
        ):
            with self.subTest(patch=patch_data), self.assertRaises(ValueError):
                create_revision(
                    self.session,
                    self.context,
                    self.config,
                    "asset",
                    AssetRevisionCreate(**patch_data),
                )

    def test_target_metadata_edit_does_not_call_models(self):
        self.ready(metadata={"ratio_mode": "auto"})
        with patch(
            "asset_library.services.search_service.BgeM3Client",
            side_effect=AssertionError("external call"),
        ):
            result = patch_metadata(
                self.session,
                self.context,
                "asset",
                AssetMetadataPatch(ratio_mode="manual", ratio_class="16:9"),
            )
        self.assertEqual(result.metadata["ratio_class"], "16:9")
        with self.assertRaises(ValueError):
            patch_metadata(
                self.session,
                self.context,
                "asset",
                AssetMetadataPatch(fields={"description": "must reindex"}),
            )

    def test_history_is_scoped_to_asset(self):
        self.ready()
        self.add_target()
        self.assertEqual(get_asset_detail(self.session, self.context, "asset", "v1").version, "v1")
        with self.assertRaises(LookupError):
            get_asset_detail(self.session, self.context, "asset", "missing")
        with self.assertRaises(LookupError):
            get_asset_detail(self.session, AuthContext("other", "project", "key", "admin"), "asset")

    def test_status_selects_latest_version_when_jobs_share_creation_time(self):
        self.ready()
        created_at = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
        self.session.add(
            ProcessingJob(
                id="z-old-job",
                version_id="v1",
                status="succeeded",
                current_stage="complete",
                progress=1.0,
                created_at=created_at,
            )
        )
        self.session.add(AssetVersion(id="v2", asset_id="asset", version_no=2, status="failed"))
        self.session.flush()
        self.session.add(
            ProcessingJob(
                id="a-new-job",
                version_id="v2",
                status="failed",
                current_stage="embedding",
                progress=0.7,
                created_at=created_at,
                last_error_json={"message": "latest revision failed"},
            )
        )
        self.session.commit()
        status = get_status(self.session, self.context, "asset")
        self.assertEqual(status["status"], "ready")
        self.assertEqual(status["version"], "v1")
        self.assertEqual(status["error"], {"message": "latest revision failed"})
        self.assertEqual(status["current_stage"], "embedding")
        self.assertEqual(status["progress"], 0.7)
        self.assertTrue(status["retryable"])

    def test_manual_retry_preserves_attempt_number_and_budget(self):
        asset, version = self.ready()
        job = ProcessingJob(
            id="job",
            version_id=version.id,
            status="failed",
            attempt_count=4,
            checkpoint_json={"parse_complete": True, "vectors_complete": True, "target_count": 8},
            operation_type="ingest",
        )
        self.session.add(job)
        self.session.commit()
        with self.assertRaises(PermissionError):
            retry_asset(
                self.session,
                AuthContext("tenant", "project", "key", "client"),
                self.config,
                "asset",
            )
        result = retry_asset(self.session, self.context, self.config, "asset")
        self.session.expire_all()
        job = self.session.get(ProcessingJob, result.job_id)
        self.assertEqual((job.status, job.attempt_count), ("queued", 4))
        self.assertEqual(job.checkpoint_json, {"retry_budget_start": 4})

    def test_manual_reindex_retry_preserves_source_partition(self):
        _, version = self.ready()
        checkpoint = {
            "source_version_id": "source",
            "changed_target_ids": ["one"],
            "copied_target_ids": ["two"],
            "vectors_complete": True,
            "parse_complete": True,
        }
        self.session.add(
            ProcessingJob(
                id="job",
                version_id=version.id,
                status="failed",
                attempt_count=2,
                checkpoint_json=checkpoint,
                operation_type="reindex",
            )
        )
        self.session.commit()
        retry_asset(self.session, self.context, self.config, "asset")
        self.session.expire_all()
        job = self.session.get(ProcessingJob, "job")
        self.assertEqual(
            job.checkpoint_json,
            {
                "source_version_id": "source",
                "changed_target_ids": ["one"],
                "copied_target_ids": ["two"],
                "retry_budget_start": 2,
            },
        )

    def test_initial_upload_rejects_speaker_confirmation(self):
        from asset_library.domain.types import StoredFile
        from asset_library.services.asset_service import create_asset

        stored = StoredFile("tenant/test.wav", "test.wav", "audio/wav", 10, "hash")
        with self.assertRaisesRegex(ValueError, "after automatic processing"):
            create_asset(
                self.session,
                self.context,
                self.config,
                "audio",
                stored,
                None,
                [],
                {
                    "audio_kind": "other",
                    "speakers": [{"speaker_id": "1", "display_name": "Someone"}],
                },
            )

    def test_parent_revision_reuses_unchanged_child_vector(self):
        self.ready(
            "text",
            {
                "parents": [
                    {"parent_id": "p1", "text": "Original text", "start_char": 0, "end_char": 13},
                    {"parent_id": "p2", "text": "Keep this text", "start_char": 15, "end_char": 29},
                ]
            },
        )
        self.add_target(
            "text",
            "Original text",
            "text_child",
            parent_id="p1",
            child_id="target",
            start_char=0,
            end_char=13,
        )
        self.session.add(
            ContentTarget(
                version_id="v1",
                target_id="keep",
                asset_type="text",
                target_type="text_child",
                text="Keep this text",
                order_index=1,
                parent_id="p2",
                child_id="keep",
                start_char=0,
                end_char=14,
                metadata_json={},
            )
        )
        self.session.commit()
        result = create_revision(
            self.session,
            self.context,
            self.config,
            "asset",
            AssetRevisionCreate(
                parent_chunks=[
                    {"parent_id": "p1", "text": "Updated text"},
                    {"parent_id": "p2", "text": "Keep this text", "start_char": 15, "end_char": 29},
                ]
            ),
        )
        job = self.session.get(ProcessingJob, result.job_id)
        self.assertEqual(job.checkpoint_json["copied_target_ids"], ["keep"])
        self.assertEqual(len(job.checkpoint_json["changed_target_ids"]), 1)
        detail = get_asset_detail(self.session, self.context, "asset")
        self.assertEqual(detail.version, "v1")

    def test_child_boundaries_require_complete_parent_slice(self):
        self.ready("text", {"parents": [{"parent_id": "parent", "text": "Some text"}]})
        self.add_target(
            "text",
            "Some text",
            "text_child",
            parent_id="parent",
            child_id="target",
            start_char=0,
            end_char=9,
        )
        for children in (
            [{"parent_id": "parent", "text": "changed", "start_char": 0, "end_char": 9}],
            [{"parent_id": "parent", "text": "text", "start_char": 5, "end_char": 9}],
        ):
            with self.subTest(children=children), self.assertRaises(ValueError):
                create_revision(
                    self.session,
                    self.context,
                    self.config,
                    "asset",
                    AssetRevisionCreate(child_chunks=children),
                )

    def test_filter_only_search_scans_beyond_first_page_without_clients(self):
        now = datetime.now(UTC)
        for i in range(230):
            asset = Asset(
                id=f"asset-{i:03}",
                tenant_id="tenant",
                project_id="project",
                asset_type="image",
                title="Image",
                status="ready",
                active_version_id=f"version-{i}",
                original_name="x.png",
                storage_key="tenant/x.png",
                size_bytes=1,
                created_at=now - timedelta(seconds=i),
            )
            version = AssetVersion(
                id=f"version-{i}",
                asset_id=asset.id,
                version_no=1,
                status="ready",
                content_json={},
                metadata_json={"ratio_class": "1:1" if i == 229 else "16:9"},
            )
            self.session.add_all([asset, version])
        self.session.commit()
        with (
            patch(
                "asset_library.services.search_service.BgeM3Client",
                side_effect=AssertionError("BGE initialized"),
            ),
            patch(
                "asset_library.services.search_service.MilvusVectorClient",
                side_effect=AssertionError("Milvus initialized"),
            ),
        ):
            service = SearchService(self.config)
            results = service.search(
                self.session, self.context, None, SearchFilters(type="image", ratio_class="1:1"), 1
            )
            service.close()
        self.assertEqual([item.asset_id for item in results.items], ["asset-229"])


if __name__ == "__main__":
    unittest.main()
