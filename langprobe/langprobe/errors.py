"""Exception types for the native SDK."""

from __future__ import annotations


class LangprobeError(Exception):
    """Base class for all langprobe SDK errors."""


class LangprobeHTTPError(LangprobeError):
    """An HTTP request to a langprobe endpoint returned a non-2xx response."""

    def __init__(self, status_code: int, body: str, url: str) -> None:
        super().__init__(f"{status_code} from {url}: {body[:200]}")
        self.status_code = status_code
        self.body = body
        self.url = url
