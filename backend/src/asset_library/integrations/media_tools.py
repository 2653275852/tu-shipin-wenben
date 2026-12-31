from __future__ import annotations

import json
import math
import subprocess
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any


class MediaToolError(RuntimeError):
    """Raised when ffprobe or ffmpeg cannot process an uploaded media file."""


@dataclass(frozen=True, slots=True)
class MediaInfo:
    duration_ms: int
    width: int | None
    height: int | None
    display_width: int | None
    display_height: int | None
    actual_ratio: str | None
    ratio_class: str | None
    rotation: int
    has_audio: bool
    has_video: bool
    format_name: str | None


def probe_media(
    path: str | Path,
    *,
    timeout_s: float = 30.0,
    max_duration_s: int = 21600,
    require_video: bool = False,
) -> MediaInfo:
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(source)
    command = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration,format_name:stream=codec_type,width,height,sample_aspect_ratio:stream_tags=rotate:stream_side_data=rotation",
        "-of",
        "json",
        str(source),
    ]
    try:
        result = subprocess.run(command, capture_output=True, check=False, timeout=timeout_s)
    except FileNotFoundError as exc:
        raise MediaToolError("ffprobe executable was not found") from exc
    except subprocess.TimeoutExpired as exc:
        raise MediaToolError(f"ffprobe timed out after {timeout_s:g}s") from exc
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace")[-1000:]
        raise MediaToolError(f"ffprobe failed: {detail}")
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise MediaToolError("ffprobe returned invalid JSON") from exc
    fmt = payload.get("format") or {}
    try:
        duration = float(fmt.get("duration", 0))
    except (TypeError, ValueError):
        duration = 0.0
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("media duration is missing or zero")
    if duration > max_duration_s:
        raise ValueError(f"media duration exceeds configured limit of {max_duration_s}s")

    streams = payload.get("streams") or []
    video = next((item for item in streams if item.get("codec_type") == "video"), None)
    audio = next((item for item in streams if item.get("codec_type") == "audio"), None)
    if require_video and video is None:
        raise ValueError("video asset has no video stream")
    width = _positive_int(video.get("width")) if video else None
    height = _positive_int(video.get("height")) if video else None
    rotation = _rotation(video) if video else 0
    display_width, display_height = width, height
    if rotation % 180:
        display_width, display_height = height, width
    actual_ratio = None
    ratio_class = None
    if display_width and display_height:
        sar = _sample_aspect_ratio(video.get("sample_aspect_ratio")) if video else Fraction(1, 1)
        ratio = (
            Fraction(display_width, display_height) / sar
            if rotation % 180
            else Fraction(display_width, display_height) * sar
        )
        actual_ratio = _format_ratio(ratio)
        ratio_class = _classify_ratio(float(ratio), image=False)
    return MediaInfo(
        duration_ms=int(round(duration * 1000)),
        width=width,
        height=height,
        display_width=display_width,
        display_height=display_height,
        actual_ratio=actual_ratio,
        ratio_class=ratio_class,
        rotation=rotation,
        has_audio=audio is not None,
        has_video=video is not None,
        format_name=fmt.get("format_name"),
    )


def extract_frames(
    path: str | Path,
    *,
    duration_ms: int,
    interval_s: int = 5,
    max_frames: int = 48,
    max_dimension: int = 1280,
    timeout_s: float = 60.0,
) -> list[tuple[int, bytes]]:
    if interval_s <= 0 or max_frames <= 0 or max_dimension <= 0:
        raise ValueError("frame extraction limits must be positive")
    source = Path(path)
    timestamps = frame_timestamps(duration_ms, interval_s, max_frames)
    frames: list[tuple[int, bytes]] = []
    scale_filter = f"scale=w='min({max_dimension},iw)':h='min({max_dimension},ih)':force_original_aspect_ratio=decrease"
    for timestamp_ms in timestamps:
        command = [
            "ffmpeg",
            "-v",
            "error",
            "-ss",
            f"{timestamp_ms / 1000:.3f}",
            "-i",
            str(source),
            "-frames:v",
            "1",
            "-vf",
            scale_filter,
            "-f",
            "image2pipe",
            "-vcodec",
            "mjpeg",
            "pipe:1",
        ]
        try:
            result = subprocess.run(command, capture_output=True, check=False, timeout=timeout_s)
        except FileNotFoundError as exc:
            raise MediaToolError("ffmpeg executable was not found") from exc
        except subprocess.TimeoutExpired as exc:
            raise MediaToolError(f"ffmpeg frame extraction timed out at {timestamp_ms}ms") from exc
        if result.returncode:
            detail = result.stderr.decode("utf-8", errors="replace")[-1000:]
            raise MediaToolError(f"ffmpeg frame extraction failed: {detail}")
        if result.stdout:
            frames.append((timestamp_ms, result.stdout))
    if not frames:
        raise MediaToolError("video did not yield any readable frames")
    return frames


def frame_timestamps(duration_ms: int, interval_s: int, max_frames: int) -> list[int]:
    """Bound the sample count while covering the whole clip, including its end."""
    if duration_ms <= 0 or interval_s <= 0 or max_frames <= 0:
        raise ValueError("duration and frame extraction limits must be positive")
    interval_ms = interval_s * 1000
    count = min(max_frames, max(1, math.ceil(duration_ms / interval_ms)))
    if count == 1:
        return [max(0, (duration_ms - 1) // 2)]
    # Avoid requesting exactly the duration because many containers yield no frame there.
    end_ms = max(0, duration_ms - min(100, max(1, duration_ms // count)))
    return sorted({round(index * end_ms / (count - 1)) for index in range(count)})


def extract_audio(
    path: str | Path,
    destination_dir: str | Path,
    *,
    timeout_s: float = 300.0,
) -> Path:
    source = Path(path)
    output_dir = Path(destination_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / "audio.wav"
    command = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-i",
        str(source),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(output),
    ]
    try:
        result = subprocess.run(command, capture_output=True, check=False, timeout=timeout_s)
    except FileNotFoundError as exc:
        raise MediaToolError("ffmpeg executable was not found") from exc
    except subprocess.TimeoutExpired as exc:
        raise MediaToolError(f"ffmpeg audio extraction timed out after {timeout_s:g}s") from exc
    if result.returncode or not output.is_file():
        detail = result.stderr.decode("utf-8", errors="replace")[-1000:]
        raise MediaToolError(f"ffmpeg audio extraction failed: {detail}")
    return output


def _rotation(video: dict[str, Any] | None) -> int:
    if not video:
        return 0
    candidates: list[Any] = []
    tags = video.get("tags") or {}
    candidates.append(tags.get("rotate"))
    for side_data in video.get("side_data_list") or []:
        if "rotation" in side_data:
            candidates.append(side_data["rotation"])
    for candidate in candidates:
        try:
            return int(round(float(candidate))) % 360
        except (TypeError, ValueError):
            continue
    return 0


def _positive_int(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _sample_aspect_ratio(value: Any) -> Fraction:
    if not value or value == "N/A":
        return Fraction(1, 1)
    try:
        ratio = Fraction(str(value).replace(":", "/"))
        return ratio if ratio > 0 else Fraction(1, 1)
    except (ValueError, ZeroDivisionError):
        return Fraction(1, 1)


def _format_ratio(value: Fraction) -> str:
    approximate = value.limit_denominator(1000)
    if approximate.numerator <= 1000 and approximate.denominator <= 1000:
        return f"{approximate.numerator}:{approximate.denominator}"
    return f"{float(value):.3f}:1"


def _classify_ratio(value: float, *, image: bool) -> str:
    if value <= 0:
        return "other"
    standards = {
        "9:16": 9 / 16,
        "16:9": 16 / 9,
        "1:1": 1.0,
        "4:3": 4 / 3,
        "3:4": 3 / 4,
    }
    if not image:
        standards = {key: standards[key] for key in ("9:16", "16:9")}
    for label, standard in standards.items():
        if abs(value - standard) / standard <= 0.01:
            return label
    return "other"
