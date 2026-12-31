from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import select
from sqlalchemy.orm import Session

from asset_library.core.config import get_settings
from asset_library.db.models import ApiCredential, Project
from asset_library.domain.types import AuthContext


def generate_api_key() -> str:
    return "al_" + secrets.token_urlsafe(36)


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def verify_key_hash(raw_key: str, expected_hash: str) -> bool:
    return hmac.compare_digest(hash_api_key(raw_key), expected_hash)


def verify_api_key(session: Session, raw_key: str) -> AuthContext:
    if not raw_key:
        raise ValueError("API key is empty")
    key_digest = hash_api_key(raw_key)
    statement = (
        select(ApiCredential, Project)
        .join(Project, ApiCredential.project_id == Project.id)
        .where(
            ApiCredential.key_hash == key_digest,
            ApiCredential.is_active.is_(True),
            Project.is_active.is_(True),
        )
    )
    row = session.execute(statement).one_or_none()
    if row is None:
        raise LookupError("invalid API key")
    credential, project = row
    if not verify_key_hash(raw_key, credential.key_hash):
        raise LookupError("invalid API key")
    return AuthContext(
        tenant_id=project.tenant_id,
        project_id=project.id,
        credential_id=credential.id,
        role=credential.role,
    )


def _encryption_key() -> bytes:
    raw = get_settings().config_encryption_key.get_secret_value().strip()
    try:
        decoded = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    except (ValueError, base64.binascii.Error):
        decoded = raw.encode("utf-8")
    if len(decoded) == 32:
        return decoded
    # Derivation lets operators supply a high-entropy secret without needing a particular encoding.
    if len(raw) >= 32:
        return hashlib.sha256(raw.encode("utf-8")).digest()
    raise ValueError("CONFIG_ENCRYPTION_KEY must decode to 32 bytes or contain 32 characters")


def encrypt_secret(plaintext: str) -> str:
    nonce = secrets.token_bytes(12)
    ciphertext = AESGCM(_encryption_key()).encrypt(nonce, plaintext.encode("utf-8"), None)
    return "aesgcm:" + base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")


def decrypt_secret(encoded: str) -> str:
    if not encoded.startswith("aesgcm:"):
        raise ValueError("secret value is not AES-GCM encrypted")
    payload = base64.urlsafe_b64decode(encoded.removeprefix("aesgcm:"))
    nonce, ciphertext = payload[:12], payload[12:]
    return AESGCM(_encryption_key()).decrypt(nonce, ciphertext, None).decode("utf-8")


def sign_download(storage_key: str, expires_at: int, secret: str | None = None) -> str:
    if secret is None:
        secret = hashlib.sha256(_encryption_key() + b"asset-download-signing").hexdigest()
    message = f"{storage_key}\n{expires_at}".encode()
    digest = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def verify_download_signature(
    storage_key: str,
    expires_at: int,
    signature: str,
    secret: str | None = None,
    now: int | None = None,
) -> bool:
    current_time = int(time.time()) if now is None else now
    if expires_at < current_time:
        return False
    return hmac.compare_digest(sign_download(storage_key, expires_at, secret), signature)


def serialize_auth_context(context: AuthContext) -> dict[str, str]:
    return {
        "tenant_id": context.tenant_id,
        "project_id": context.project_id,
        "credential_id": context.credential_id,
        "role": context.role,
    }


def stable_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
