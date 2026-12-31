from __future__ import annotations

import logging
import threading

from asset_library.db.session import SessionLocal
from asset_library.services.config_service import get_active_config, get_config_for_revision
from asset_library.services.ingestion_service import (
    JobClaim,
    LeaseLostError,
    claim_next_job,
    fail_job,
    heartbeat,
)
from asset_library.workers.dispatch import process_job

logger = logging.getLogger(__name__)


class WorkerRunner:
    def __init__(self) -> None:
        self._shutdown = threading.Event()

    def run_once(self) -> bool:
        session = SessionLocal()
        try:
            config = get_active_config(session)
            claim = claim_next_job(
                session,
                config.worker_lease_s,
                include_attempt=True,
                max_attempts=config.max_attempts,
            )
        finally:
            session.close()
        if claim is None:
            return False
        assert isinstance(claim, JobClaim)
        config = self._config_for_job(claim.job_id)
        heartbeat_stop = threading.Event()
        heartbeat_thread = threading.Thread(
            target=self._heartbeat_loop,
            args=(
                claim.job_id,
                claim.attempt_no,
                config.worker_lease_s,
                config.worker_heartbeat_s,
                heartbeat_stop,
            ),
            name=f"job-heartbeat-{claim.job_id[:8]}",
            daemon=True,
        )
        heartbeat_thread.start()
        try:
            process_job(claim.job_id, claim.attempt_no)
        except LeaseLostError:
            logger.warning("processing lease was reclaimed for job %s", claim.job_id)
        except Exception as exc:
            # Provider exception text can include URLs and credentials. Store a redacted error.
            logger.error("processing job %s failed with %s", claim.job_id, type(exc).__name__)
            session = SessionLocal()
            try:
                fail_job(session, claim.job_id, exc, config, claim.attempt_no)
            finally:
                session.close()
        finally:
            heartbeat_stop.set()
            heartbeat_thread.join(timeout=max(1, config.worker_heartbeat_s))
        return True

    def run_forever(self) -> None:
        logger.info("asset library worker started")
        while not self._shutdown.is_set():
            try:
                did_work = self.run_once()
                if not did_work:
                    self._shutdown.wait(self._active_config().worker_poll_interval_s)
            except Exception as exc:
                logger.error("worker queue iteration failed with %s", type(exc).__name__)
                self._shutdown.wait(5)
        logger.info("asset library worker stopped")

    def stop(self) -> None:
        self._shutdown.set()

    @staticmethod
    def _config_for_job(job_id: str):
        from asset_library.db.models import ProcessingJob

        session = SessionLocal()
        try:
            job = session.get(ProcessingJob, job_id)
            if job is None:
                raise LookupError("processing job not found")
            return get_config_for_revision(session, job.config_revision_id)
        finally:
            session.close()

    @staticmethod
    def _active_config():
        session = SessionLocal()
        try:
            return get_active_config(session)
        finally:
            session.close()

    @staticmethod
    def _heartbeat_loop(job_id, attempt_no, lease_seconds, interval_seconds, stop):
        interval = max(1, min(interval_seconds, lease_seconds // 3 or 1))
        while not stop.wait(interval):
            session = SessionLocal()
            try:
                if not heartbeat(session, job_id, lease_seconds, attempt_no):
                    return
            except Exception as exc:
                logger.error("heartbeat failed for job %s with %s", job_id, type(exc).__name__)
            finally:
                session.close()


def run_forever() -> None:
    WorkerRunner().run_forever()
