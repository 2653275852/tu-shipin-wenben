from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from asset_library.db.models import Asset, AssetVersion, ContentTarget, ProcessingJob
from asset_library.db.session import SessionLocal
from asset_library.domain.types import ContentTargetInput
from asset_library.integrations.bge_m3_client import BgeM3Client
from asset_library.integrations.milvus_client import MilvusVectorClient
from asset_library.processors.audio_processor import AudioProcessor
from asset_library.processors.image_processor import ImageProcessor
from asset_library.processors.text_processor import TextProcessor
from asset_library.processors.video_processor import VideoProcessor
from asset_library.services.config_service import get_config_for_revision
from asset_library.services.ingestion_service import assert_job_ownership, update_stage
from asset_library.services.publishing_service import publish_version
from asset_library.storage.local_files import LocalFileStorage


def process_job(job_id: str, attempt_no: int | None = None) -> None:
    session = SessionLocal()
    bge = None
    milvus = None
    try:
        job = session.get(ProcessingJob, job_id)
        if job is None:
            raise LookupError("processing job not found")
        if job.status == "succeeded":
            return
        if attempt_no is None:
            attempt_no = job.attempt_count
        version = session.get(AssetVersion, job.version_id)
        if version is None:
            raise LookupError("asset version not found")
        asset = session.get(Asset, version.asset_id)
        if asset is None:
            raise LookupError("asset not found")
        config = get_config_for_revision(session, job.config_revision_id)
        if job.operation_type == "ingest":
            _prepare_ingest(session, job_id, asset, version, config, attempt_no)
        elif job.operation_type != "reindex":
            raise ValueError("unsupported processing operation")
        # Read the persisted targets so retries always embed the same accepted parse.
        targets = list(
            session.scalars(
                select(ContentTarget)
                .where(ContentTarget.version_id == version.id)
                .order_by(ContentTarget.order_index)
            ).all()
        )
        checkpoint = dict(session.get(ProcessingJob, job_id).checkpoint_json or {})
        if targets and not checkpoint.get("vectors_complete"):
            bge = BgeM3Client(config)
            milvus = MilvusVectorClient(config)
            update_stage(session, job_id, "vector_collection", 0.55, attempt_no)
            milvus.ensure_collection()
            if job.operation_type == "reindex":
                _write_revision_vectors(
                    session, job_id, asset, version, targets, config, bge, milvus, attempt_no
                )
            else:
                _embed_targets(session, job_id, asset, version.id, targets, bge, milvus, attempt_no)
            job = assert_job_ownership(session, job_id, attempt_no)
            job.checkpoint_json = {**dict(job.checkpoint_json or {}), "vectors_complete": True}
            session.commit()
        update_stage(session, job_id, "publish", 0.95, attempt_no)
        publish_version(session, job_id, attempt_no)
    finally:
        if bge is not None:
            bge.close()
        if milvus is not None:
            milvus.close()
        session.close()


def _prepare_ingest(session, job_id, asset, version, config, attempt_no) -> None:
    job = session.get(ProcessingJob, job_id)
    if (job.checkpoint_json or {}).get("parse_complete"):
        return
    storage = LocalFileStorage(config)
    path = storage.resolve(asset.storage_key, root=getattr(asset, "storage_root", None))
    processor = _processor_for(asset.asset_type)
    fields = dict(version.metadata_json or {})
    update_stage(session, job_id, "metadata", 0.1, attempt_no)
    result = processor.process(path, asset.id, version.id, config, fields=fields)
    if len({target.target_id for target in result.targets}) != len(result.targets):
        raise ValueError("processor returned duplicate target IDs")
    if any(not target.text.strip() for target in result.targets):
        raise ValueError("processor returned an empty searchable target")
    job = assert_job_ownership(session, job_id, attempt_no)
    # This replacement and its checkpoint commit together. A failed parse leaves no targets.
    session.execute(delete(ContentTarget).where(ContentTarget.version_id == version.id))
    version.content_json = dict(result.metadata)
    metadata = dict(version.metadata_json or {})
    metadata.update(result.metadata)
    if result.warnings:
        metadata["warnings"] = result.warnings
    version.metadata_json = metadata
    session.add_all(_target_row(version.id, target) for target in result.targets)
    job.checkpoint_json = {
        **dict(job.checkpoint_json or {}),
        "parse_complete": True,
        "target_count": len(result.targets),
    }
    job.current_stage = "parsed"
    job.progress = 0.5
    session.commit()


def _same_embedding_profile(session: Session, source_version_id: str, config) -> bool:
    source_job = session.scalar(
        select(ProcessingJob).where(ProcessingJob.version_id == source_version_id)
    )
    if source_job is None:
        return False
    source_config = get_config_for_revision(session, source_job.config_revision_id)
    names = (
        "bge_m3_api_base_url",
        "bge_m3_max_length",
        "dense_dimension",
        "milvus_uri",
        "milvus_collection",
    )
    return all(getattr(source_config, name) == getattr(config, name) for name in names)


def _write_revision_vectors(
    session, job_id, asset, version, targets, config, bge, milvus, attempt_no
):
    checkpoint = dict(session.get(ProcessingJob, job_id).checkpoint_json or {})
    source_version_id = checkpoint.get("source_version_id")
    changed_ids = set(checkpoint.get("changed_target_ids", []))
    copied_ids = set(checkpoint.get("copied_target_ids", []))
    target_ids = {target.target_id for target in targets}
    if target_ids != changed_ids | copied_ids or changed_ids & copied_ids:
        raise ValueError("revision copy and changed-target lists must partition the new targets")
    if copied_ids and (
        not source_version_id or not _same_embedding_profile(session, source_version_id, config)
    ):
        # A new model endpoint or collection requires new embeddings for every target.
        changed_ids = target_ids
        copied_ids = set()
    if copied_ids:
        update_stage(session, job_id, "copy_vectors", 0.6, attempt_no)
        milvus.copy_targets_to_version(source_version_id, version.id, sorted(copied_ids))
    changed_targets = [target for target in targets if target.target_id in changed_ids]
    _embed_targets(session, job_id, asset, version.id, changed_targets, bge, milvus, attempt_no)


def _embed_targets(session, job_id, asset, version_id, targets, bge, milvus, attempt_no):
    if not targets:
        return
    update_stage(session, job_id, "embedding", 0.7, attempt_no)
    vectors = bge.embed_texts([target.text for target in targets])
    records = [
        _vector_record(asset, version_id, target, vector)
        for target, vector in zip(targets, vectors, strict=True)
    ]
    # Recheck after the remote call, before writing the idempotent version/target records.
    update_stage(session, job_id, "vector_write", 0.85, attempt_no)
    milvus.upsert_targets(records)


def _processor_for(asset_type: str):
    processors = {
        "text": TextProcessor,
        "image": ImageProcessor,
        "video": VideoProcessor,
        "audio": AudioProcessor,
    }
    try:
        return processors[asset_type]()
    except KeyError as exc:
        raise ValueError(f"unsupported asset type: {asset_type}") from exc


def _target_row(version_id: str, target: ContentTargetInput) -> ContentTarget:
    return ContentTarget(
        version_id=version_id,
        target_id=target.target_id,
        asset_type=target.asset_type,
        target_type=target.target_type,
        text=target.text,
        order_index=target.order_index,
        start_ms=target.start_ms,
        end_ms=target.end_ms,
        parent_id=target.parent_id,
        child_id=target.child_id,
        heading_path=target.heading_path,
        start_char=target.start_char,
        end_char=target.end_char,
        metadata_json=target.metadata,
    )


def _vector_record(asset, version_id: str, target, vector: list[float]) -> dict:
    return {
        "tenant_id": asset.tenant_id,
        "asset_id": asset.id,
        "asset_type": asset.asset_type,
        "version_id": version_id,
        "target_id": target.target_id,
        "target_type": target.target_type,
        "dense_vector": vector,
    }
