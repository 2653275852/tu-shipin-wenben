from __future__ import annotations

import io
import uuid
from fractions import Fraction
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps, UnidentifiedImageError

from asset_library.domain.types import ContentTargetInput, ProcessingResult, RuntimeConfig
from asset_library.integrations.vision_api import VisionApiClient

_NAMESPACE = uuid.UUID("a446f80c-ecce-4508-a35b-5cd5900a3d97")


class ImageProcessor:
    def __init__(self, vision_client: VisionApiClient | None = None) -> None:
        self.vision_client = vision_client

    def process(
        self,
        path: str | Path,
        asset_id: str,
        version_id: str,
        config: RuntimeConfig,
        **kwargs: Any,
    ) -> ProcessingResult:
        source = Path(path)
        try:
            with Image.open(source) as image:
                oriented = ImageOps.exif_transpose(image)
                width, height = oriented.size
                if width < 1 or height < 1:
                    raise ValueError("image dimensions must be positive")
                actual_ratio = Fraction(width, height)
                normalized = _as_jpeg(oriented, config.video_max_frame_dimension)
        except (UnidentifiedImageError, OSError) as exc:
            raise ValueError(f"image file could not be decoded: {exc}") from exc
        client = self.vision_client or VisionApiClient(config)
        try:
            understanding = client.describe_image(normalized, content_type="image/jpeg")
        finally:
            if self.vision_client is None:
                client.close()

        description = _text_field(understanding, "description", "summary", "caption")
        visible_text = _text_field(understanding, "visible_text", "ocr_text", "text")
        people = _string_values(understanding.get("people"))
        places = _string_values(understanding.get("places"))
        vector_text = "\n".join(part for part in (description, visible_text) if part).strip()
        target_id = str(uuid.uuid5(_NAMESPACE, f"{asset_id}:{version_id}:image"))
        targets = []
        if not vector_text:
            raise ValueError("image analysis produced no searchable description or visible text")
        if vector_text:
            targets.append(
                ContentTargetInput(
                    target_id=target_id,
                    asset_type="image",
                    target_type="image_summary",
                    text=vector_text,
                    metadata={
                        "description": description,
                        "visible_text": visible_text,
                        "people": people,
                        "places": places,
                    },
                )
            )
        fields = kwargs.get("fields") if isinstance(kwargs.get("fields"), dict) else {}
        actual_ratio_class = _classify(float(actual_ratio))
        ratio_mode = fields.get("ratio_mode", "auto")
        metadata = {
            "display_width": width,
            "display_height": height,
            "actual_ratio": _ratio_label(actual_ratio),
            "actual_ratio_class": actual_ratio_class,
            "ratio_mode": ratio_mode,
            "ratio_class": fields.get("ratio_class")
            if ratio_mode == "manual"
            else actual_ratio_class,
            "description": description,
            "visible_text": visible_text,
            "people": people,
            "places": places,
            "vision_response": understanding,
        }
        return ProcessingResult(targets=targets, metadata=metadata)


def _as_jpeg(image: Image.Image, max_dimension: int) -> bytes:
    output_image = image.copy()
    if max_dimension > 0 and max(output_image.size) > max_dimension:
        output_image.thumbnail((max_dimension, max_dimension), Image.Resampling.LANCZOS)
    if output_image.mode not in {"RGB", "L"}:
        background = Image.new("RGB", output_image.size, "white")
        if "A" in output_image.getbands():
            background.paste(output_image, mask=output_image.getchannel("A"))
        else:
            background.paste(output_image.convert("RGB"))
        output_image = background
    elif output_image.mode == "L":
        output_image = output_image.convert("RGB")
    buffer = io.BytesIO()
    output_image.save(buffer, format="JPEG", quality=88, optimize=True)
    return buffer.getvalue()


def _ratio_label(ratio: Fraction) -> str:
    approximate = ratio.limit_denominator(100)
    return f"{approximate.numerator}:{approximate.denominator}"


def _classify(ratio: float) -> str:
    options = {"9:16": 9 / 16, "16:9": 16 / 9, "1:1": 1.0, "4:3": 4 / 3, "3:4": 3 / 4}
    for label, expected in options.items():
        if abs(ratio - expected) / expected <= 0.01:
            return label
    return "other"


def _text_field(payload: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _string_values(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return []
