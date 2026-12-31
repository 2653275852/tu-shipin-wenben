from __future__ import annotations

import base64
import json
import mimetypes
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import httpx

from asset_library.domain.types import RuntimeConfig
from asset_library.integrations.errors import ModelApiError, request_error


class VisionApiError(ModelApiError):
    """Raised when the vision provider cannot analyze an image or frame batch."""


class VisionApiClient:
    def __init__(self, config: RuntimeConfig, *, client: httpx.Client | None = None) -> None:
        self.config = config
        self._client = client or httpx.Client(timeout=config.vision_timeout_s)
        self._owns_client = client is None

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def describe_image(
        self,
        image: bytes | str | Path,
        *,
        content_type: str | None = None,
        prompt: str | None = None,
    ) -> dict[str, Any]:
        raw, mime = self._read_image(image, content_type)
        return self._complete(
            [
                {"type": "text", "text": prompt or self._image_prompt()},
                {"type": "image_url", "image_url": {"url": self._data_url(raw, mime)}},
            ]
        )

    def describe_video_frames(
        self,
        frames: Sequence[tuple[int, bytes]],
        *,
        prompt: str | None = None,
    ) -> dict[str, Any]:
        if not frames:
            raise ValueError("At least one video frame is required")
        content: list[dict[str, Any]] = [
            {
                "type": "text",
                "text": prompt
                or (
                    "Analyze these video frames in timestamp order. Return JSON with "
                    '"summary" and "segments". Each segment has start_ms, end_ms, '
                    "description, people, and places. Do not invent identities."
                ),
            }
        ]
        for timestamp_ms, frame in frames:
            content.append({"type": "text", "text": f"Frame timestamp: {timestamp_ms} ms"})
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": self._data_url(frame, "image/jpeg")},
                }
            )
        return self._complete(content)

    def _complete(self, content: list[dict[str, Any]]) -> dict[str, Any]:
        if not self.config.vision_api_base_url or not self.config.vision_model:
            raise VisionApiError("Vision API URL and model must be configured", retryable=False)
        headers = self._headers(self.config.vision_api_key)
        payload = {
            "model": self.config.vision_model,
            "messages": [{"role": "user", "content": content}],
            "response_format": {"type": "json_object"},
        }
        endpoint = self._chat_url(self.config.vision_api_base_url)
        try:
            response = self._client.post(endpoint, headers=headers, json=payload)
            response.raise_for_status()
            body = response.json()
            result_text = body["choices"][0]["message"]["content"]
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise request_error(VisionApiError, "Vision API", exc) from exc
        if isinstance(result_text, list):
            result_text = "".join(
                str(part.get("text", "")) for part in result_text if isinstance(part, dict)
            )
        if not isinstance(result_text, str):
            raise VisionApiError("Vision API response content must be text")
        try:
            decoded = json.loads(result_text)
        except json.JSONDecodeError as exc:
            raise VisionApiError("Vision API did not return valid JSON content") from exc
        if not isinstance(decoded, dict):
            raise VisionApiError("Vision API JSON content must be an object")
        return decoded

    @staticmethod
    def _read_image(image: bytes | str | Path, content_type: str | None) -> tuple[bytes, str]:
        if isinstance(image, bytes):
            raw = image
            mime = content_type or "image/jpeg"
        else:
            path = Path(image)
            raw = path.read_bytes()
            mime = content_type or mimetypes.guess_type(path.name)[0] or "image/jpeg"
        if not mime.startswith("image/"):
            raise ValueError("Vision input content_type must be an image MIME type")
        return raw, mime

    @staticmethod
    def _data_url(raw: bytes, mime: str) -> str:
        encoded = base64.b64encode(raw).decode("ascii")
        return f"data:{mime};base64,{encoded}"

    @staticmethod
    def _headers(api_key: str | None) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        return headers

    @staticmethod
    def _chat_url(base_url: str) -> str:
        base = base_url.rstrip("/") + "/"
        if base.rstrip("/").endswith("/chat/completions"):
            return base.rstrip("/")
        return urljoin(base, "chat/completions")

    @staticmethod
    def _image_prompt() -> str:
        return (
            "Describe the visible image and extract readable text. Return JSON with "
            '"description", "visible_text", "people", and "places". Leave uncertain '
            "names empty and do not infer identities from appearance."
        )
