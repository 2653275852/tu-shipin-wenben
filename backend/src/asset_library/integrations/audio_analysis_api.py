from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import httpx

from asset_library.domain.types import RuntimeConfig
from asset_library.integrations.errors import ModelApiError, request_error


class AudioAnalysisApiError(ModelApiError):
    """Raised when audio feature analysis fails or returns invalid data."""


class AudioAnalysisApiClient:
    def __init__(self, config: RuntimeConfig, *, client: httpx.Client | None = None) -> None:
        self.config = config
        self._client = client or httpx.Client(timeout=config.audio_analysis_timeout_s)
        self._owns_client = client is None

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def analyze_audio(
        self,
        audio_path: str | Path,
        segments: list[dict[str, Any]],
    ) -> dict[str, Any]:
        if not self.config.audio_analysis_api_base_url:
            raise AudioAnalysisApiError(
                "Audio analysis API URL must be configured", retryable=False
            )
        path = Path(audio_path)
        if not path.is_file():
            raise FileNotFoundError(path)
        endpoint = self.config.audio_analysis_api_base_url.rstrip("/") + "/"
        endpoint = urljoin(endpoint, self.config.audio_analysis_path.lstrip("/"))
        headers = {"Accept": "application/json"}
        if self.config.audio_analysis_api_key:
            headers["Authorization"] = f"Bearer {self.config.audio_analysis_api_key}"
        data = {"segments": json.dumps(segments, ensure_ascii=False)}
        if self.config.audio_analysis_model:
            data["model"] = self.config.audio_analysis_model
        try:
            with path.open("rb") as audio_file:
                response = self._client.post(
                    endpoint,
                    headers=headers,
                    data=data,
                    files={"file": (path.name, audio_file, "application/octet-stream")},
                )
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise request_error(AudioAnalysisApiError, "Audio analysis API", exc) from exc
        if not isinstance(body, dict):
            raise AudioAnalysisApiError("Audio analysis response must be a JSON object")
        speakers = body.get("speakers", [])
        features = body.get("segments", body.get("features", []))
        if not isinstance(speakers, list) or not isinstance(features, list):
            raise AudioAnalysisApiError("Audio analysis speakers and segments must be lists")
        normalized_speakers = [
            self._normalize_speaker(item) for item in speakers if isinstance(item, dict)
        ]
        normalized_segments = [
            self._normalize_segment(item) for item in features if isinstance(item, dict)
        ]
        return {"speakers": normalized_speakers, "segments": normalized_segments}

    @staticmethod
    def _normalize_speaker(item: dict[str, Any]) -> dict[str, Any]:
        return {
            "speaker_id": str(item.get("speaker_id", item.get("id", ""))),
            "display_name": None,
            "voice_gender": item.get("voice_gender"),
            "timbre_tags": AudioAnalysisApiClient._string_list(item.get("timbre_tags", [])),
        }

    @staticmethod
    def _normalize_segment(item: dict[str, Any]) -> dict[str, Any]:
        return {
            "segment_id": str(item.get("segment_id", item.get("id")))
            if item.get("segment_id", item.get("id")) is not None
            else None,
            "speaker_id": item.get("speaker_id"),
            "start_ms": AudioAnalysisApiClient._integer(item.get("start_ms")),
            "end_ms": AudioAnalysisApiClient._integer(item.get("end_ms")),
            "pitch_hz": AudioAnalysisApiClient._number(item.get("pitch_hz")),
            "speaking_rate_wpm": AudioAnalysisApiClient._number(
                item.get("speaking_rate_wpm", item.get("speaking_rate"))
            ),
            "pause_intervals": AudioAnalysisApiClient._normalize_pauses(
                item.get("pause_intervals", item.get("pauses", []))
            ),
            "timbre_tags": AudioAnalysisApiClient._string_list(item.get("timbre_tags", [])),
        }

    @staticmethod
    def _integer(value: Any) -> int | None:
        if value is None:
            return None
        try:
            return int(value)
        except (TypeError, ValueError, OverflowError):
            return None

    @staticmethod
    def _number(value: Any) -> float | None:
        if value is None:
            return None
        try:
            number = float(value)
            return number if math.isfinite(number) and number >= 0 else None
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _string_list(value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        return [str(item).strip() for item in value if str(item).strip()]

    @staticmethod
    def _normalize_pauses(value: Any) -> list[dict[str, int]]:
        if not isinstance(value, list):
            return []
        output: list[dict[str, int]] = []
        for pause in value:
            if isinstance(pause, dict):
                start = AudioAnalysisApiClient._integer(pause.get("start_ms"))
                end = AudioAnalysisApiClient._integer(pause.get("end_ms"))
            elif isinstance(pause, (list, tuple)) and len(pause) >= 2:
                start = AudioAnalysisApiClient._integer(pause[0])
                end = AudioAnalysisApiClient._integer(pause[1])
            else:
                continue
            if start is not None and end is not None and end >= start:
                output.append({"start_ms": start, "end_ms": end})
        return output
