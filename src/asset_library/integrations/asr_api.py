from __future__ import annotations

import math
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import httpx

from asset_library.domain.types import RuntimeConfig
from asset_library.integrations.errors import ModelApiError, request_error


class AsrApiError(ModelApiError):
    """Raised when the configured transcription provider fails."""


class AsrApiClient:
    def __init__(self, config: RuntimeConfig, *, client: httpx.Client | None = None) -> None:
        self.config = config
        self._client = client or httpx.Client(timeout=config.asr_timeout_s)
        self._owns_client = client is None

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def transcribe(self, audio_path: str | Path) -> dict[str, Any]:
        if not self.config.asr_api_base_url or not self.config.asr_model:
            raise AsrApiError("ASR API URL and model must be configured", retryable=False)
        path = Path(audio_path)
        if not path.is_file():
            raise FileNotFoundError(path)
        headers = {"Accept": "application/json"}
        if self.config.asr_api_key:
            headers["Authorization"] = f"Bearer {self.config.asr_api_key}"
        endpoint = self._endpoint(self.config.asr_api_base_url)
        try:
            with path.open("rb") as audio_file:
                response = self._client.post(
                    endpoint,
                    headers=headers,
                    data={
                        "model": self.config.asr_model,
                        "response_format": "verbose_json",
                        "timestamp_granularities[]": "segment",
                    },
                    files={"file": (path.name, audio_file, "application/octet-stream")},
                )
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise request_error(AsrApiError, "ASR transcription", exc) from exc
        if not isinstance(body, dict):
            raise AsrApiError("ASR response must be a JSON object")
        text = body.get("text", "")
        if not isinstance(text, str):
            raise AsrApiError("ASR response text must be a string")
        segments = body.get("segments") or body.get("chunks") or []
        if not isinstance(segments, list):
            raise AsrApiError("ASR response segments must be a list")
        normalized: list[dict[str, Any]] = []
        for index, segment in enumerate(segments):
            if not isinstance(segment, dict):
                continue
            start_ms = self._segment_time_ms(segment, "start", "start_ms")
            end_ms = self._segment_time_ms(segment, "end", "end_ms", fallback=start_ms)
            segment_text = segment.get("text", "")
            if not isinstance(segment_text, str):
                continue
            normalized.append(
                {
                    "segment_id": str(segment.get("segment_id", segment.get("id", index))),
                    "start_ms": start_ms,
                    "end_ms": max(start_ms, end_ms),
                    "text": segment_text.strip(),
                    "speaker_id": segment.get("speaker_id"),
                }
            )
        return {"text": text, "segments": normalized, "language": body.get("language")}

    @staticmethod
    def _endpoint(base_url: str) -> str:
        base = base_url.rstrip("/") + "/"
        if base.rstrip("/").endswith("/audio/transcriptions"):
            return base.rstrip("/")
        return urljoin(base, "audio/transcriptions")

    @staticmethod
    def _to_ms(value: Any) -> int:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return 0
        if not math.isfinite(number) or number < 0:
            return 0
        return int(round(number * 1000))

    @classmethod
    def _segment_time_ms(
        cls,
        segment: dict[str, Any],
        seconds_key: str,
        milliseconds_key: str,
        *,
        fallback: int = 0,
    ) -> int:
        if milliseconds_key in segment:
            try:
                return max(0, int(segment[milliseconds_key]))
            except (TypeError, ValueError, OverflowError):
                return fallback
        return cls._to_ms(segment.get(seconds_key, fallback / 1000))
