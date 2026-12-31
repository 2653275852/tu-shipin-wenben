from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from asset_library.db.models import (
    Asset,
    AssetVersion,
    Base,
    ContentTarget,
    ProcessingAttempt,
    ProcessingJob,
    Project,
    SystemConfigRevision,
    Tenant,
)
from asset_library.domain.types import ContentTargetInput, ProcessingResult, RuntimeConfig
from asset_library.services.ingestion_service import (
    JobClaim,
    LeaseLostError,
    claim_next_job,
    fail_job,
    heartbeat,
    update_stage,
)
from asset_library.services.publishing_service import publish_version


@pytest.fixture
def worker_db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'queue.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False, autoflush=False)
    with factory() as session:
        session.add(Tenant(id="tenant", name="Tenant"))
        session.add(Project(id="project", tenant_id="tenant", name="Project"))
        session.add(SystemConfigRevision(id=1, config_json={}, is_active=True))
        session.add(
            Asset(
                id="asset",
                tenant_id="tenant",
                project_id="project",
                asset_type="text",
                title="Original title",
                original_name="source.txt",
                storage_key="tenant/source.txt",
                size_bytes=12,
                status="processing",
            )
        )
        session.add(AssetVersion(id="v1", asset_id="asset", version_no=1, status="staging"))
        session.add(ProcessingJob(id="job", version_id="v1", config_revision_id=1, status="queued"))
        session.commit()
    yield factory
    engine.dispose()


def claim(factory):
    with factory() as session:
        # Configuration reads before the claim must be safe.
        session.scalar(select(SystemConfigRevision))
        result = claim_next_job(session, 120, include_attempt=True)
        assert isinstance(result, JobClaim)
        return result


def test_expired_lease_is_reclaimed_and_old_attempt_is_fenced(worker_db):
    first = claim(worker_db)
    with worker_db() as session:
        job = session.get(ProcessingJob, "job")
        job.lease_until = datetime.now(UTC) - timedelta(seconds=1)
        session.commit()
    second = claim(worker_db)
    assert second.attempt_no == first.attempt_no + 1
    with worker_db() as session:
        assert not heartbeat(session, "job", 120, first.attempt_no)
        with pytest.raises(LeaseLostError):
            update_stage(session, "job", "publish", 0.9, first.attempt_no)
        assert heartbeat(session, "job", 120, second.attempt_no)
        assert (
            session.get(
                ProcessingAttempt,
                session.scalar(
                    select(ProcessingAttempt.id).where(
                        ProcessingAttempt.attempt_no == first.attempt_no
                    )
                ),
            ).finished_at
            is not None
        )


def test_publish_completes_job_and_keeps_newer_active_version(worker_db):
    token = claim(worker_db)
    with worker_db() as session:
        session.add(AssetVersion(id="v2", asset_id="asset", version_no=2, status="ready"))
        session.get(Asset, "asset").active_version_id = "v2"
        session.commit()
        publish_version(session, "job", token.attempt_no)
    with worker_db() as session:
        assert session.get(Asset, "asset").active_version_id == "v2"
        assert session.get(AssetVersion, "v1").status == "superseded"
        assert session.get(ProcessingJob, "job").status == "succeeded"
        assert session.scalar(select(ProcessingAttempt)).finished_at is not None


def test_publish_and_job_success_commit_together(worker_db):
    token = claim(worker_db)
    with worker_db() as session:
        publish_version(session, "job", token.attempt_no)
    with worker_db() as session:
        assert session.get(Asset, "asset").active_version_id == "v1"
        assert session.get(AssetVersion, "v1").status == "ready"
        assert session.get(ProcessingJob, "job").status == "succeeded"
        assert session.get(ProcessingJob, "job").lease_until is None


def test_retry_budget_can_be_reset_without_resetting_attempt_history(worker_db):
    token = claim(worker_db)
    config = replace(RuntimeConfig(revision_id=1), max_attempts=2, retry_delays_s=(0,))
    with worker_db() as session:
        fail_job(session, "job", RuntimeError("temporarily unavailable"), config, token.attempt_no)
        assert session.get(ProcessingJob, "job").status == "retry_wait"
    token = claim(worker_db)
    with worker_db() as session:
        fail_job(session, "job", RuntimeError("temporarily unavailable"), config, token.attempt_no)
        assert session.get(ProcessingJob, "job").status == "failed"
        job = session.get(ProcessingJob, "job")
        job.checkpoint_json = {"retry_budget_start": token.attempt_no}
        job.status = "queued"
        session.commit()
    token = claim(worker_db)
    with worker_db() as session:
        fail_job(session, "job", RuntimeError("temporarily unavailable"), config, token.attempt_no)
        assert session.get(ProcessingJob, "job").status == "retry_wait"
        assert session.scalar(select(func.count()).select_from(ProcessingAttempt)) == 3


def test_non_retryable_provider_error_is_terminal(worker_db):
    from asset_library.integrations.errors import ModelApiError

    token = claim(worker_db)
    with worker_db() as session:
        fail_job(
            session,
            "job",
            ModelApiError("invalid response", retryable=False),
            RuntimeConfig(1),
            token.attempt_no,
        )
        assert session.get(ProcessingJob, "job").status == "failed"


def test_parse_checkpoint_prevents_duplicate_targets_on_embedding_retry(
    worker_db, monkeypatch, tmp_path
):
    from asset_library.workers import dispatch

    source = tmp_path / "source.txt"
    source.write_text("sample", encoding="utf-8")
    processor = Mock()
    processor.process.return_value = ProcessingResult(
        targets=[ContentTargetInput("target", "text", "text_chunk", "sample")],
        metadata={"title": "random storage title"},
    )
    storage = Mock()
    storage.resolve.return_value = source
    monkeypatch.setattr(dispatch, "SessionLocal", worker_db)
    monkeypatch.setattr(dispatch, "LocalFileStorage", lambda config: storage)
    monkeypatch.setattr(dispatch, "_processor_for", lambda asset_type: processor)
    monkeypatch.setattr(
        dispatch, "get_config_for_revision", lambda session, revision_id: RuntimeConfig(1)
    )
    bge = Mock()
    bge.embed_texts.side_effect = [RuntimeError("temporary embedding failure"), [[0.1] * 1024]]
    milvus = Mock()
    monkeypatch.setattr(dispatch, "BgeM3Client", lambda config: bge)
    monkeypatch.setattr(dispatch, "MilvusVectorClient", lambda config: milvus)
    first = claim(worker_db)
    with pytest.raises(RuntimeError, match="temporary"):
        dispatch.process_job("job", first.attempt_no)
    with worker_db() as session:
        fail_job(
            session,
            "job",
            RuntimeError("temporary"),
            replace(RuntimeConfig(1), retry_delays_s=(0,)),
            first.attempt_no,
        )
        assert session.scalar(select(func.count()).select_from(ContentTarget)) == 1
    second = claim(worker_db)
    dispatch.process_job("job", second.attempt_no)
    with worker_db() as session:
        assert session.scalar(select(func.count()).select_from(ContentTarget)) == 1
        assert session.get(ProcessingJob, "job").status == "succeeded"
        assert session.get(Asset, "asset").title == "Original title"
    assert processor.process.call_count == 1
    assert milvus.upsert_targets.call_count == 1


def test_repeated_crashes_exhaust_recovery_budget(worker_db):
    with worker_db() as session:
        session.get(SystemConfigRevision, 1).config_json = {"max_attempts": 1}
        session.commit()
    token = claim(worker_db)
    with worker_db() as session:
        session.get(ProcessingJob, "job").lease_until = datetime.now(UTC) - timedelta(seconds=1)
        session.commit()
        assert (
            claim_next_job(session, 120, include_attempt=True, max_attempts=token.attempt_no)
            is None
        )
        assert session.get(ProcessingJob, "job").status == "failed"
        assert session.scalar(select(ProcessingAttempt)).finished_at is not None


def test_sql_changes_are_rolled_back_when_lease_is_lost(worker_db):
    token = claim(worker_db)
    with worker_db() as session:
        session.get(ProcessingJob, "job").lease_until = datetime.now(UTC) - timedelta(seconds=1)
        session.commit()
    with worker_db() as session:
        session.get(Asset, "asset").title = "stale result"
        with pytest.raises(LeaseLostError):
            update_stage(session, "job", "publish", 0.95, token.attempt_no)
    with worker_db() as session:
        assert session.get(Asset, "asset").title == "Original title"


def test_reindex_reembeds_all_targets_when_embedding_profile_changes(worker_db, monkeypatch):
    from asset_library.workers import dispatch

    token = claim(worker_db)
    with worker_db() as session:
        job = session.get(ProcessingJob, "job")
        job.operation_type = "reindex"
        job.checkpoint_json = {
            "source_version_id": "old-version",
            "changed_target_ids": [],
            "copied_target_ids": ["target"],
        }
        session.add(
            ContentTarget(
                version_id="v1",
                target_id="target",
                asset_type="text",
                target_type="text_chunk",
                text="sample",
            )
        )
        session.commit()
    monkeypatch.setattr(dispatch, "SessionLocal", worker_db)
    monkeypatch.setattr(
        dispatch, "get_config_for_revision", lambda session, revision_id: RuntimeConfig(1)
    )
    monkeypatch.setattr(dispatch, "_same_embedding_profile", lambda *args: False)
    bge = Mock()
    bge.embed_texts.return_value = [[0.1] * 1024]
    milvus = Mock()
    monkeypatch.setattr(dispatch, "BgeM3Client", lambda config: bge)
    monkeypatch.setattr(dispatch, "MilvusVectorClient", lambda config: milvus)
    dispatch.process_job("job", token.attempt_no)
    bge.embed_texts.assert_called_once_with(["sample"])
    milvus.copy_targets_to_version.assert_not_called()
    with worker_db() as session:
        assert session.get(ProcessingJob, "job").status == "succeeded"


def test_claim_uses_pinned_lease_and_attempt_budget(worker_db):
    with worker_db() as session:
        session.get(SystemConfigRevision, 1).config_json = {
            "worker_lease_s": 300,
            "worker_heartbeat_s": 60,
            "max_attempts": 4,
        }
        session.get(SystemConfigRevision, 1).is_active = False
        session.add(
            SystemConfigRevision(
                id=2,
                is_active=True,
                config_json={
                    "worker_lease_s": 3,
                    "worker_heartbeat_s": 1,
                    "max_attempts": 1,
                },
            )
        )
        job = session.get(ProcessingJob, "job")
        job.attempt_count = 1
        session.commit()
        token = claim_next_job(session, 3, include_attempt=True, max_attempts=1)
        assert isinstance(token, JobClaim)
        assert token.attempt_no == 2
        job = session.get(ProcessingJob, "job")
        assert (job.lease_until - job.heartbeat_at).total_seconds() == 300


def test_claim_honors_pinned_crash_limit_over_active_defaults(worker_db):
    token = claim(worker_db)
    with worker_db() as session:
        session.get(SystemConfigRevision, 1).config_json = {"max_attempts": 1}
        session.get(ProcessingJob, "job").lease_until = datetime.now(UTC) - timedelta(seconds=1)
        session.commit()
        result = claim_next_job(session, 300, include_attempt=True, max_attempts=9)
        assert result is None
        assert session.get(ProcessingJob, "job").status == "failed"
        assert session.get(ProcessingJob, "job").attempt_count == token.attempt_no


def test_claim_without_config_revision_uses_supplied_fallbacks(worker_db):
    with worker_db() as session:
        session.get(ProcessingJob, "job").config_revision_id = None
        session.commit()
        token = claim_next_job(session, 45, include_attempt=True, max_attempts=1)
        assert isinstance(token, JobClaim)
        job = session.get(ProcessingJob, "job")
        assert (job.lease_until - job.heartbeat_at).total_seconds() == 45
        job.lease_until = datetime.now(UTC) - timedelta(seconds=1)
        session.commit()
        assert claim_next_job(session, 45, include_attempt=True, max_attempts=1) is None
        assert session.get(ProcessingJob, "job").status == "failed"


def test_vector_checkpoint_resumes_publication_without_remote_calls(worker_db, monkeypatch):
    from asset_library.workers import dispatch

    token = claim(worker_db)
    with worker_db() as session:
        session.get(ProcessingJob, "job").checkpoint_json = {
            "parse_complete": True,
            "vectors_complete": True,
            "target_count": 1,
        }
        session.add(
            ContentTarget(
                version_id="v1",
                target_id="target",
                asset_type="text",
                target_type="text_child",
                text="sample",
                parent_id="parent",
            )
        )
        session.commit()
    monkeypatch.setattr(dispatch, "SessionLocal", worker_db)
    monkeypatch.setattr(
        dispatch, "get_config_for_revision", lambda session, revision_id: RuntimeConfig(1)
    )
    remote_factory = Mock(side_effect=AssertionError("remote request must not be made"))
    monkeypatch.setattr(dispatch, "BgeM3Client", remote_factory)
    monkeypatch.setattr(dispatch, "MilvusVectorClient", remote_factory)
    monkeypatch.setattr(dispatch, "_processor_for", remote_factory)
    dispatch.process_job("job", token.attempt_no)
    with worker_db() as session:
        assert session.get(ProcessingJob, "job").status == "succeeded"
        assert session.get(Asset, "asset").active_version_id == "v1"
    remote_factory.assert_not_called()


def test_exhausted_job_does_not_block_later_eligible_job(worker_db):
    with worker_db() as session:
        session.get(SystemConfigRevision, 1).config_json = {"max_attempts": 1}
        job = session.get(ProcessingJob, "job")
        job.attempt_count = 1
        job.created_at = datetime.now(UTC) - timedelta(minutes=1)
        session.add(AssetVersion(id="v2", asset_id="asset", version_no=2, status="staging"))
        session.add(
            ProcessingJob(id="job-next", version_id="v2", config_revision_id=1, status="queued")
        )
        session.commit()
        token = claim_next_job(session, 120, include_attempt=True)
        assert isinstance(token, JobClaim)
        assert token.job_id == "job-next"
        assert session.get(ProcessingJob, "job").status == "failed"
        assert session.get(ProcessingJob, "job-next").status == "running"
