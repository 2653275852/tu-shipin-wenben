from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


class DatabaseSettings(BaseSettings):
    """Read the database location before encrypted runtime settings are needed."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="",
        extra="ignore",
    )

    database_url: str = "sqlite:///data/asset_library.db"

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        if make_url(value).drivername not in {"sqlite", "mysql+pymysql"}:
            raise ValueError("DATABASE_URL must use sqlite or mysql+pymysql")
        return value


class Settings(DatabaseSettings):
    """Process bootstrap settings required before the SQL config store is available."""

    config_encryption_key: SecretStr = Field(..., min_length=32)

    @field_validator("config_encryption_key")
    @classmethod
    def validate_encryption_key(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("CONFIG_ENCRYPTION_KEY cannot be blank")
        return value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def get_database_url() -> str:
    return DatabaseSettings().database_url


def ensure_sqlite_parent(database_url: str) -> None:
    """Create the parent directory for file-backed SQLite URLs."""
    url = make_url(database_url)
    if url.drivername != "sqlite" or not url.database or url.database == ":memory:":
        return
    Path(url.database).expanduser().parent.mkdir(parents=True, exist_ok=True)
