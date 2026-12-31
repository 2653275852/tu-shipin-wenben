from __future__ import annotations

import hashlib
import os
import uuid
from pathlib import Path
from typing import BinaryIO

from fastapi import UploadFile

from asset_library.domain.types import RuntimeConfig, StoredFile


class LocalFileStorage:
    def __init__(self, config: RuntimeConfig):
        self.root = Path(config.upload_root).expanduser().resolve()
        self.max_upload_bytes = config.max_upload_bytes

    async def save_upload(self, upload: UploadFile, tenant_id: str) -> StoredFile:
        safe_tenant = _safe_component(tenant_id)
        destination_dir = self.root / safe_tenant
        destination_dir.mkdir(parents=True, exist_ok=True)
        original_name = Path((upload.filename or "upload.bin").replace("\\", "/")).name
        suffix = Path(original_name).suffix.lower()
        if not suffix or len(suffix) > 12 or not suffix[1:].isalnum():
            raise ValueError("a supported filename extension is required")
        storage_name = uuid.uuid4().hex + suffix
        temporary_path = destination_dir / f".{storage_name}.upload"
        final_path = destination_dir / storage_name
        digest = hashlib.sha256()
        size = 0
        try:
            with temporary_path.open("xb") as output:
                while chunk := await upload.read(1024 * 1024):
                    size += len(chunk)
                    if size > self.max_upload_bytes:
                        raise ValueError(f"upload exceeds {self.max_upload_bytes} bytes")
                    digest.update(chunk)
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
            if size == 0:
                raise ValueError("empty uploads are not allowed")
            os.replace(temporary_path, final_path)
        except Exception:
            temporary_path.unlink(missing_ok=True)
            raise
        return StoredFile(
            storage_key=f"{safe_tenant}/{storage_name}",
            original_name=original_name,
            content_type=upload.content_type or "application/octet-stream",
            size_bytes=size,
            sha256=digest.hexdigest(),
            storage_root=str(self.root),
        )

    def resolve(self, storage_key: str, root: str | None = None) -> Path:
        base = Path(root).expanduser().resolve() if root else self.root
        candidate = (base / storage_key).resolve()
        if candidate == base or base not in candidate.parents:
            raise ValueError("invalid storage key")
        return candidate

    def open_asset(self, storage_key: str, mode: str = "rb") -> BinaryIO:
        return self.resolve(storage_key).open(mode)

    def remove_asset(self, storage_key: str) -> None:
        self.resolve(storage_key).unlink(missing_ok=True)


def _safe_component(value: str) -> str:
    cleaned = "".join(char for char in value if char.isalnum() or char in "-_")
    if not cleaned or cleaned != value:
        raise ValueError("invalid tenant identifier")
    return cleaned
