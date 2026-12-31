from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any
from urllib.parse import urljoin

import httpx

from asset_library.domain.types import RuntimeConfig
from asset_library.integrations.errors import ModelApiError, request_error


class BgeM3Error(ModelApiError):
    """Raised when the configured BGE-M3 API fails or returns invalid vectors."""


class BgeM3Client:
    def __init__(
        self,
        config: RuntimeConfig,
        *,
        client: httpx.Client | None = None,
        batch_size: int = 32,
    ) -> None:
        self.config = config
        self._client = client or httpx.Client(timeout=config.bge_m3_timeout_s)
        self._owns_client = client is None
        self.batch_size = max(1, batch_size)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def embed_texts(self, texts: Sequence[str], max_length: int | None = None) -> list[list[float]]:
        values = list(texts)
        if not values:
            return []
        if any(not isinstance(text, str) or not text.strip() for text in values):
            raise ValueError("BGE-M3 input texts must be non-empty strings")

        output: list[list[float]] = []
        for start in range(0, len(values), self.batch_size):
            batch = values[start : start + self.batch_size]
            payload = {
                "sentences": batch,
                "batch_size": min(self.batch_size, len(batch)),
                "max_length": max_length or self.config.bge_m3_max_length,
                "return_dense": True,
                "return_sparse": False,
                "return_colbert_vecs": False,
            }
            try:
                response = self._client.post(
                    urljoin(self.config.bge_m3_api_base_url.rstrip("/") + "/", "embed"),
                    json=payload,
                )
                response.raise_for_status()
                body = response.json()
            except (httpx.HTTPError, ValueError) as exc:
                raise request_error(BgeM3Error, "BGE-M3 /embed", exc) from exc

            vectors = body.get("dense_vecs") if isinstance(body, dict) else None
            if not isinstance(vectors, list) or len(vectors) != len(batch):
                raise BgeM3Error(
                    "BGE-M3 response dense_vecs count does not match request", retryable=False
                )
            for vector in vectors:
                if not isinstance(vector, list) or len(vector) != self.config.dense_dimension:
                    raise BgeM3Error(
                        f"BGE-M3 vector dimension must be {self.config.dense_dimension}",
                        retryable=False,
                    )
                try:
                    normalized = [float(item) for item in vector]
                except (TypeError, ValueError) as exc:
                    raise BgeM3Error(
                        "BGE-M3 response contains a non-numeric vector value", retryable=False
                    ) from exc
                if any(isinstance(item, bool) for item in vector) or not all(
                    math.isfinite(item) for item in normalized
                ):
                    raise BgeM3Error(
                        "BGE-M3 response contains an invalid vector value", retryable=False
                    )
                output.append(normalized)
        return output

    def health(self) -> dict[str, Any]:
        try:
            response = self._client.get(
                urljoin(self.config.bge_m3_api_base_url.rstrip("/") + "/", "health")
            )
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise request_error(BgeM3Error, "BGE-M3 /health", exc) from exc
        if not isinstance(body, dict):
            raise BgeM3Error("BGE-M3 /health response must be a JSON object")
        return body
