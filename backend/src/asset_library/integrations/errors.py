from __future__ import annotations

import httpx


class ModelApiError(RuntimeError):
    """Provider failure with an explicit retry policy and no response body or URL."""

    def __init__(
        self, message: str, *, status_code: int | None = None, retryable: bool = True
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


def request_error(error_type: type[ModelApiError], provider: str, exc: Exception) -> ModelApiError:
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        return error_type(
            f"{provider} returned HTTP {status}",
            status_code=status,
            retryable=status in {408, 409, 425, 429} or status >= 500,
        )
    if isinstance(exc, httpx.TimeoutException):
        return error_type(f"{provider} request timed out")
    if isinstance(exc, httpx.RequestError):
        return error_type(f"{provider} transport failed")
    return error_type(f"{provider} returned an invalid response", retryable=False)
