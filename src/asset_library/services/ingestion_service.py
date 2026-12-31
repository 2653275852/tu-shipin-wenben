from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select, text, update
from sqlalchemy.orm import Session

from asset_library.db.models import Asset, AssetVersion, ProcessingAttempt, ProcessingJob
from asset_library.services.config_service import get_config_for_revision


class LeaseLostError(RuntimeError):
    """The attempt no longer owns the processing lease."""


@dataclass(frozen=True, slots=True)
class JobClaim:
    job_id: str
    attempt_no: int


def _now() -> datetime:
    return datetime.now(UTC)


def claim_next_job(
    session: Session,
    lease_seconds: int,
    *,
    include_attempt: bool = False,
    max_attempts: int | None = None,
) -> str | JobClaim | None:
    """Claim one job atomically. Call with a clean session and retain the attempt token."""
    if session.new or session.dirty or session.deleted:
        raise ValueError("job claiming requires a clean session")
    # End configuration reads before obtaining the queue lock.
    session.rollback()
    dialect = session.get_bind().dialect.name
    if dialect == "sqlite":
        session.execute(text("BEGIN IMMEDIATE"))
    now = _now()
    eligible = or_(
        (
            ProcessingJob.status.in_(("queued", "retry_wait"))
            & (ProcessingJob.next_attempt_at.is_(None) | (ProcessingJob.next_attempt_at <= now))
        ),
        (
            (ProcessingJob.status == "running")
            & ProcessingJob.lease_until.is_not(None)
            & (ProcessingJob.lease_until <= now)
        ),
    )
    statement = select(ProcessingJob).where(eligible).order_by(ProcessingJob.created_at).limit(1)
    if dialect == "mysql":
        statement = statement.with_for_update(skip_locked=True)
    while True:
        job = session.scalar(statement)
        if job is None:
            session.commit()
            return None
        job_lease_seconds, job_max_attempts = lease_seconds, max_attempts
        if job.config_revision_id:
            # Queue ownership, heartbeats and failure policy share the job's snapshot.
            pinned_config = get_config_for_revision(session, job.config_revision_id)
            job_lease_seconds = pinned_config.worker_lease_s
            job_max_attempts = pinned_config.max_attempts
        budget_start = int((job.checkpoint_json or {}).get("retry_budget_start", 0))
        if job_max_attempts is None or job.attempt_count - budget_start < job_max_attempts:
            break
        detail = {
            "type": "RetryBudgetExhausted",
            "message": "worker recovery exhausted the retry budget",
        }
        job.status = "failed"
        job.current_stage = "failed"
        job.lease_until = None
        job.next_attempt_at = None
        job.last_error_json = detail
        previous = session.scalar(
            select(ProcessingAttempt).where(
                ProcessingAttempt.job_id == job.id,
                ProcessingAttempt.attempt_no == job.attempt_count,
            )
        )
        if previous and previous.finished_at is None:
            previous.finished_at = now
            previous.error_json = detail
        version = session.get(AssetVersion, job.version_id)
        if version and version.status not in {"ready", "superseded"}:
            version.status = "failed"
            asset = session.get(Asset, version.asset_id)
            if asset:
                asset.status = "ready" if asset.active_version_id else "failed"
        session.flush()
    if job.status == "running":
        previous = session.scalar(
            select(ProcessingAttempt).where(
                ProcessingAttempt.job_id == job.id,
                ProcessingAttempt.attempt_no == job.attempt_count,
            )
        )
        if previous and previous.finished_at is None:
            previous.finished_at = now
            previous.error_json = {"type": "LeaseExpired", "message": "worker lease expired"}
    now = _now()
    job.status = "running"
    job.current_stage = job.current_stage or "starting"
    job.attempt_count += 1
    job.heartbeat_at = now
    job.lease_until = now + timedelta(seconds=job_lease_seconds)
    job.next_attempt_at = None
    session.add(ProcessingAttempt(job_id=job.id, attempt_no=job.attempt_count, started_at=now))
    claim = JobClaim(job.id, job.attempt_count)
    session.commit()
    return claim if include_attempt else claim.job_id


def assert_job_ownership(
    session: Session, job_id: str, attempt_no: int | None = None
) -> ProcessingJob:
    """Acquire a write lock and fence every durable change against a reclaimed lease."""
    now = _now()
    predicates = [
        ProcessingJob.id == job_id,
        ProcessingJob.status == "running",
        ProcessingJob.lease_until > now,
    ]
    if attempt_no is not None:
        predicates.append(ProcessingJob.attempt_count == attempt_no)
    with session.no_autoflush:
        result = session.execute(
            update(ProcessingJob)
            .where(*predicates)
            .values(heartbeat_at=ProcessingJob.heartbeat_at)
            .execution_options(synchronize_session=False)
        )
    if result.rowcount != 1:
        session.rollback()
        raise LeaseLostError("processing lease is no longer owned by this attempt")
    job = session.scalar(
        select(ProcessingJob)
        .where(ProcessingJob.id == job_id)
        .execution_options(populate_existing=True)
    )
    if job is None:
        raise LeaseLostError("processing job no longer exists")
    return job


def heartbeat(
    session: Session, job_id: str, lease_seconds: int, attempt_no: int | None = None
) -> bool:
    now = _now()
    predicates = [
        ProcessingJob.id == job_id,
        ProcessingJob.status == "running",
        ProcessingJob.lease_until > now,
    ]
    if attempt_no is not None:
        predicates.append(ProcessingJob.attempt_count == attempt_no)
    result = session.execute(
        update(ProcessingJob)
        .where(*predicates)
        .values(heartbeat_at=now, lease_until=now + timedelta(seconds=lease_seconds))
        .execution_options(synchronize_session=False)
    )
    session.commit()
    return result.rowcount == 1


def update_stage(
    session: Session, job_id: str, stage: str, progress: float, attempt_no: int | None = None
) -> None:
    job = assert_job_ownership(session, job_id, attempt_no)
    job.current_stage = stage
    job.progress = min(1.0, max(0.0, progress))
    session.commit()


def finish_attempt(session: Session, job: ProcessingJob) -> None:
    job.status = "succeeded"
    job.current_stage = "complete"
    job.progress = 1.0
    job.lease_until = None
    job.heartbeat_at = _now()
    job.next_attempt_at = None
    job.last_error_json = None
    attempt = session.scalar(
        select(ProcessingAttempt).where(
            ProcessingAttempt.job_id == job.id, ProcessingAttempt.attempt_no == job.attempt_count
        )
    )
    if attempt:
        attempt.finished_at = _now()


def complete_job(session: Session, job_id: str, attempt_no: int | None = None) -> None:
    job = session.get(ProcessingJob, job_id)
    if job and job.status == "succeeded":
        return
    job = assert_job_ownership(session, job_id, attempt_no)
    version = session.get(AssetVersion, job.version_id)
    if version is None or version.status not in {"ready", "superseded"}:
        raise ValueError("unpublished version cannot complete a processing job")
    finish_attempt(session, job)
    session.commit()


def _safe_error(error: Exception) -> dict[str, str]:
    # Providers may include credential-bearing URLs in exception messages.
    message = str(error)
    message = re.sub(r"https?://[^\s'\"]+", "[remote endpoint]", message)
    message = re.sub(r"(?i)(bearer\s+|api[_-]?key[=: ]+|token[=: ]+)\S+", r"\1[redacted]", message)
    return {"type": type(error).__name__, "message": message[:2000]}


def fail_job(
    session: Session, job_id: str, error: Exception, config, attempt_no: int | None = None
) -> None:
    session.rollback()
    try:
        job = assert_job_ownership(session, job_id, attempt_no)
    except LeaseLostError:
        return
    now = _now()
    detail = _safe_error(error)
    retryable = getattr(
        error, "retryable", not isinstance(error, (ValueError, PermissionError, FileNotFoundError))
    )
    response = getattr(error, "response", None)
    status_code = getattr(error, "status_code", None) or getattr(response, "status_code", None)
    cause = error.__cause__
    if status_code is None and cause is not None:
        status_code = getattr(getattr(cause, "response", None), "status_code", None)
    if (
        status_code is not None
        and 400 <= status_code < 500
        and status_code not in {408, 409, 425, 429}
    ):
        retryable = False
    budget_start = int((job.checkpoint_json or {}).get("retry_budget_start", 0))
    attempts_used = job.attempt_count - budget_start
    if retryable and attempts_used < config.max_attempts:
        index = min(max(attempts_used - 1, 0), len(config.retry_delays_s) - 1)
        delay = config.retry_delays_s[index] if config.retry_delays_s else 30
        job.status = "retry_wait"
        job.next_attempt_at = now + timedelta(seconds=delay)
        job.current_stage = "retry_wait"
    else:
        job.status = "failed"
        job.current_stage = "failed"
        job.next_attempt_at = None
        version = session.get(AssetVersion, job.version_id)
        if version and version.status not in {"ready", "superseded"}:
            version.status = "failed"
            asset = session.get(Asset, version.asset_id)
            if asset:
                asset.status = "ready" if asset.active_version_id else "failed"
    job.last_error_json = detail
    job.lease_until = None
    attempt = session.scalar(
        select(ProcessingAttempt).where(
            ProcessingAttempt.job_id == job_id, ProcessingAttempt.attempt_no == job.attempt_count
        )
    )
    if attempt:
        attempt.finished_at = now
        attempt.error_json = detail
    session.commit()
