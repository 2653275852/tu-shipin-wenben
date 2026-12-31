from __future__ import annotations

import tempfile
import uuid
from pathlib import Path
from typing import Any

from asset_library.domain.types import ContentTargetInput, ProcessingResult, RuntimeConfig
from asset_library.integrations.asr_api import AsrApiClient
from asset_library.integrations.media_tools import extract_audio, extract_frames, probe_media
from asset_library.integrations.vision_api import VisionApiClient

_NAMESPACE = uuid.UUID("12f7bb2a-b421-4ff2-9059-19a27c548298")


class VideoProcessor:
    def __init__(
        self,
        vision_client: VisionApiClient | None = None,
        asr_client: AsrApiClient | None = None,
    ) -> None:
        self.vision_client = vision_client
        self.asr_client = asr_client

    def process(
        self,
        path: str | Path,
        asset_id: str,
        version_id: str,
        config: RuntimeConfig,
        **kwargs: Any,
    ) -> ProcessingResult:
        source = Path(path)
        media = probe_media(source, max_duration_s=config.max_video_duration_s, require_video=True)
        frames = extract_frames(
            source,
            duration_ms=media.duration_ms,
            interval_s=config.video_frame_interval_s,
            max_frames=config.video_max_frames,
            max_dimension=config.video_max_frame_dimension,
        )
        vision = self.vision_client or VisionApiClient(config)
        asr = (self.asr_client or AsrApiClient(config)) if media.has_audio else None
        try:
            understanding = vision.describe_video_frames(frames)
            transcription: dict[str, Any] = {"text": "", "segments": [], "language": None}
            if media.has_audio:
                with tempfile.TemporaryDirectory(prefix="asset-video-audio-") as temp_dir:
                    audio_path = extract_audio(source, temp_dir)
                    transcription = asr.transcribe(audio_path)
        finally:
            if self.vision_client is None:
                vision.close()
            if self.asr_client is None and asr is not None:
                asr.close()

        targets: list[ContentTargetInput] = []
        summary = _text(understanding, "summary", "description")
        if summary:
            targets.append(
                ContentTargetInput(
                    target_id=str(uuid.uuid5(_NAMESPACE, f"{asset_id}:{version_id}:summary")),
                    asset_type="video",
                    target_type="video_summary",
                    text=summary,
                    order_index=0,
                    metadata={
                        "people": _strings(understanding.get("people")),
                        "places": _strings(understanding.get("places")),
                    },
                )
            )

        video_segments = _video_segments(understanding.get("segments"), media.duration_ms)
        for index, segment in enumerate(video_segments):
            description = _text(segment, "description", "summary", "text")
            if not description:
                continue
            targets.append(
                ContentTargetInput(
                    target_id=str(uuid.uuid5(_NAMESPACE, f"{asset_id}:{version_id}:frame:{index}")),
                    asset_type="video",
                    target_type="video_segment",
                    text=description,
                    order_index=index + 1,
                    start_ms=segment["start_ms"],
                    end_ms=segment["end_ms"],
                    metadata={
                        "people": _strings(segment.get("people")),
                        "places": _strings(segment.get("places")),
                    },
                )
            )

        transcript_segments = _normalize_transcript(
            transcription.get("segments"), media.duration_ms
        )
        if (
            not transcript_segments
            and isinstance(transcription.get("text"), str)
            and transcription["text"].strip()
        ):
            transcript_segments = [
                {"start_ms": 0, "end_ms": media.duration_ms, "text": transcription["text"].strip()}
            ]
        for index, segment in enumerate(transcript_segments):
            targets.append(
                ContentTargetInput(
                    target_id=str(uuid.uuid5(_NAMESPACE, f"{asset_id}:{version_id}:audio:{index}")),
                    asset_type="video",
                    target_type="video_segment",
                    text=segment["text"],
                    order_index=len(video_segments) + index + 1,
                    start_ms=segment["start_ms"],
                    end_ms=segment["end_ms"],
                    metadata={
                        "content_kind": "transcript",
                        "speaker_id": segment.get("speaker_id"),
                    },
                )
            )
        if not targets:
            raise ValueError(
                "video analysis produced no searchable summary, segment, or transcript"
            )
        fields = kwargs.get("fields") if isinstance(kwargs.get("fields"), dict) else {}
        ratio_mode = fields.get("ratio_mode", "auto")
        people = _strings(understanding.get("people"))
        places = _strings(understanding.get("places"))
        for segment in video_segments:
            people.extend(_strings(segment.get("people")))
            places.extend(_strings(segment.get("places")))
        return ProcessingResult(
            targets=targets,
            metadata={
                "duration_ms": media.duration_ms,
                "display_width": media.display_width,
                "display_height": media.display_height,
                "actual_ratio": media.actual_ratio,
                "actual_ratio_class": media.ratio_class,
                "ratio_mode": ratio_mode,
                "ratio_class": fields.get("ratio_class")
                if ratio_mode == "manual"
                else media.ratio_class,
                "rotation": media.rotation,
                "summary": summary,
                "people": list(dict.fromkeys(people)),
                "places": list(dict.fromkeys(places)),
                "video_segments": video_segments,
                "transcript": transcription.get("text", ""),
                "transcript_segments": transcript_segments,
                "language": transcription.get("language"),
                "sampled_frame_times_ms": [timestamp for timestamp, _ in frames],
            },
        )


def _text(payload: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


def _video_segments(value: Any, duration_ms: int) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    result = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            continue
        start = _time_ms(item, "start_ms", "start")
        end = _time_ms(item, "end_ms", "end", fallback=start)
        if "start_ms" not in item and "start" not in item:
            start = min(index * 1000, duration_ms)
        if "end_ms" not in item and "end" not in item:
            end = min(duration_ms, start + 5000)
        start = min(max(start, 0), duration_ms)
        end = min(max(end, start), duration_ms)
        result.append({**item, "start_ms": start, "end_ms": end})
    return result


def _normalize_transcript(value: Any, duration_ms: int) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    result = []
    for item in value:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("text"), str)
            or not item["text"].strip()
        ):
            continue
        start = min(max(_time_ms(item, "start_ms", "start"), 0), duration_ms)
        end = min(max(_time_ms(item, "end_ms", "end", fallback=start), start), duration_ms)
        result.append({**item, "start_ms": start, "end_ms": end, "text": item["text"].strip()})
    return result


def _time_ms(
    item: dict[str, Any], millisecond_key: str, seconds_key: str, *, fallback: int = 0
) -> int:
    if millisecond_key in item:
        try:
            return max(0, int(item[millisecond_key]))
        except (TypeError, ValueError):
            return fallback
    try:
        seconds = max(0.0, float(item.get(seconds_key, fallback / 1000)))
    except (TypeError, ValueError):
        return fallback
    return int(round(seconds * 1000))
