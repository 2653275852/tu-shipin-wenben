from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ConfigPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    values: dict[str, Any] = Field(min_length=1)


class ConfigView(BaseModel):
    revision_id: int
    values: dict[str, Any]
    secret_configured: dict[str, bool]
