from __future__ import annotations

import math
import uuid
from pathlib import Path
from typing import Any

from asset_library.domain.types import ContentTargetInput, ProcessingResult, RuntimeConfig
from asset_library.integrations.asr_api import AsrApiClient
from asset_library.integrations.audio_analysis_api import AudioAnalysisApiClient
from asset_library.integrations.media_tools import probe_media

_NAMESPACE = uuid.UUID("b590d75e-1638-41e4-946d-a02690d4a09b")


class AudioProcessor:
    def __init__(
        self,
        asr_client: AsrApiClient | None = None,
        audio_analysis_client: AudioAnalysisApiClient | None = None,
    ) -> None:
        self.asr_client = asr_client
        self.audio_analysis_client = audio_analysis_client

    def process(
        self,
        path: str | Path,
        asset_id: str,
        version_id: str,
        config: RuntimeConfig,
        **kwargs: Any,
    ) -> ProcessingResult:
        source = Path(path)
        media = probe_media(source, max_duration_s=config.max_video_duration_s)
        if not media.has_audio:
            raise ValueError("audio asset has no audio stream")
        asr = self.asr_client or AsrApiClient(config)
        analysis = self.audio_analysis_client or AudioAnalysisApiClient(config)
        try:
            transcription = asr.transcribe(source)
            segments = _normalize_segments(transcription.get("segments", []), media.duration_ms)
            if (
                not segments
                and isinstance(transcription.get("text"), str)
                and transcription["text"].strip()
            ):
                segments = [
                    {
                        "segment_id": "0",
                        "start_ms": 0,
                        "end_ms": media.duration_ms,
                        "text": transcription["text"].strip(),
                        "speaker_id": None,
                    }
                ]
            acoustic = analysis.analyze_audio(source, segments)
        finally:
            if self.asr_client is None:
                asr.close()
            if self.audio_analysis_client is None:
                analysis.close()

        acoustic_segments = acoustic.get("segments", []) if isinstance(acoustic, dict) else []
        speakers = acoustic.get("speakers", []) if isinstance(acoustic, dict) else []
        speaker_by_id = {
            str(item.get("speaker_id")): item
            for item in speakers
            if isinstance(item, dict) and item.get("speaker_id")
        }
        targets: list[ContentTargetInput] = []
        enriched_segments: list[dict[str, Any]] = []
        for index, segment in enumerate(segments):
            feature = _match_features(segment, acoustic_segments)
            speaker_id = feature.get("speaker_id") or segment.get("speaker_id")
            record = {**segment, **feature, "speaker_id": speaker_id}
            enriched_segments.append(record)
            text = str(segment.get("text", "")).strip()
            if text:
                targets.append(
                    ContentTargetInput(
                        target_id=str(
                            uuid.uuid5(_NAMESPACE, f"{asset_id}:{version_id}:segment:{index}")
                        ),
                        asset_type="audio",
                        target_type="audio_transcript_segment",
                        text=text,
                        order_index=index,
                        start_ms=int(segment.get("start_ms", 0)),
                        end_ms=int(segment.get("end_ms", 0)),
                        metadata={
                            "speaker_id": speaker_id,
                            "pitch_hz": feature.get("pitch_hz"),
                            "speaking_rate_wpm": feature.get("speaking_rate_wpm"),
                            "pause_intervals": feature.get("pause_intervals", []),
                            "timbre_tags": feature.get("timbre_tags", []),
                        },
                    )
                )
        fields = kwargs.get("fields") if isinstance(kwargs.get("fields"), dict) else {}
        metadata = {
            "duration_ms": media.duration_ms,
            "speech_status": "transcribed" if segments else "no_speech",
            "transcript": transcription.get("text", ""),
            "transcript_segments": enriched_segments,
            "speakers": [
                {**speaker, "display_name": speaker.get("display_name")}
                for speaker in speaker_by_id.values()
            ],
            "audio_kind": fields.get("audio_kind"),
            "voice_gender": fields.get("voice_gender"),
            "authorization_ref": fields.get("authorization_ref"),
            "audio_features": acoustic,
        }
        return ProcessingResult(targets=targets, metadata=metadata)


def _match_features(segment: dict[str, Any], candidates: Any) -> dict[str, Any]:
    """Match provider features to ASR IDs or overlap while preserving ASR coordinates."""
    if not isinstance(candidates, list):
        candidates = []
    valid = [item for item in candidates if isinstance(item, dict)]
    segment_id = str(segment["segment_id"])
    exact = [
        item
        for item in valid
        if item.get("segment_id") is not None and str(item["segment_id"]) == segment_id
    ]
    start, end = segment["start_ms"], segment["end_ms"]
    matched: list[tuple[dict[str, Any], int]] = []
    for item in exact or valid:
        try:
            left, right = int(item["start_ms"]), int(item["end_ms"])
            overlap = max(0, min(end, right) - max(start, left))
        except (KeyError, TypeError, ValueError, OverflowError):
            overlap = max(1, end - start) if exact else 0
        if overlap or exact:
            matched.append((item, max(1, overlap)))
    result: dict[str, Any] = {
        "pitch_hz": None,
        "speaking_rate_wpm": None,
        "pause_intervals": [],
        "timbre_tags": [],
    }
    for key in ("pitch_hz", "speaking_rate_wpm"):
        numbers = []
        for item, weight in matched:
            try:
                value = float(item[key])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if math.isfinite(value) and value >= 0:
                numbers.append((value, weight))
        if numbers:
            result[key] = sum(value * weight for value, weight in numbers) / sum(
                weight for _, weight in numbers
            )
    speaker_weights: dict[str, int] = {}
    tags: list[str] = []
    pauses: set[tuple[int, int]] = set()
    for item, weight in matched:
        if item.get("speaker_id") is not None:
            speaker = str(item["speaker_id"])
            speaker_weights[speaker] = speaker_weights.get(speaker, 0) + weight
        for tag in item.get("timbre_tags", []) or []:
            if isinstance(tag, str) and tag.strip() and tag.strip() not in tags:
                tags.append(tag.strip())
        for pause in item.get("pause_intervals", []) or []:
            if not isinstance(pause, dict):
                continue
            try:
                left, right = max(start, int(pause["start_ms"])), min(end, int(pause["end_ms"]))
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if right > left:
                pauses.add((left, right))
    if speaker_weights:
        result["speaker_id"] = max(speaker_weights, key=speaker_weights.get)
    result["timbre_tags"] = tags
    result["pause_intervals"] = [
        {"start_ms": left, "end_ms": right} for left, right in sorted(pauses)
    ]
    return result


def _normalize_segments(value: Any, duration_ms: int) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    segments: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            continue
        text = item.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        try:
            start = max(0, int(item.get("start_ms", 0)))
            end = max(start, int(item.get("end_ms", start)))
        except (TypeError, ValueError):
            start, end = 0, 0
        if duration_ms:
            start = min(start, duration_ms)
            end = min(max(start, end), duration_ms)
        segments.append(
            {
                "segment_id": str(item.get("segment_id", index)),
                "start_ms": start,
                "end_ms": end,
                "text": text.strip(),
                "speaker_id": item.get("speaker_id"),
            }
        )
    return segments
