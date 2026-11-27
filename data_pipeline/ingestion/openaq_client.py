"""Small OpenAQ v3 client with pagination and bounded retry behavior."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any
from time import monotonic

import requests


class OpenAQError(RuntimeError):
    """Raised for OpenAQ authentication, API, or response errors."""


class OpenAQClient:
    # OpenAQ documents a general-use limit of 60 requests/minute.
    MIN_REQUEST_INTERVAL_SECONDS = 1.05

    def __init__(self, api_key: str | None = None, base_url: str | None = None) -> None:
        self.api_key = api_key or os.getenv("OPENAQ_API_KEY")
        if not self.api_key:
            raise OpenAQError(
                "OPENAQ_API_KEY is not set. Create an OpenAQ Explorer key and set it "
                "as a local environment variable; do not put it in source code."
            )
        self.base_url = (base_url or os.getenv("OPENAQ_BASE_URL") or "https://api.openaq.org/v3").rstrip("/")
        self.session = requests.Session()
        self.session.headers.update({"X-API-Key": self.api_key, "Accept": "application/json"})
        self._last_request_at: float | None = None

    def get_page(self, path: str, params: dict[str, Any] | None = None) -> tuple[dict[str, Any], bytes]:
        url = f"{self.base_url}/{path.lstrip('/')}"
        for attempt in range(5):
            if self._last_request_at is not None:
                remaining = self.MIN_REQUEST_INTERVAL_SECONDS - (monotonic() - self._last_request_at)
                if remaining > 0:
                    time.sleep(remaining)
            try:
                self._last_request_at = monotonic()
                response = self.session.get(url, params=params, timeout=(10, 45))
            except requests.RequestException as exc:
                if attempt == 4:
                    raise OpenAQError(f"OpenAQ request failed after retries: {exc}") from exc
                time.sleep(min(2**attempt, 16))
                continue
            if response.status_code == 429 or response.status_code >= 500:
                if attempt == 4:
                    request_id = response.headers.get("x-request-id") or response.headers.get("x-correlation-id")
                    details = response.text[:1000].strip() or "<empty response body>"
                    request_info = f"; request id: {request_id}" if request_id else ""
                    raise OpenAQError(
                        f"OpenAQ returned HTTP {response.status_code} after retries for "
                        f"{response.url}{request_info}. Response: {details}"
                    )
                retry_after = response.headers.get("Retry-After")
                try:
                    delay = float(retry_after) if retry_after else min(2**attempt, 16)
                except ValueError:
                    delay = min(2**attempt, 16)
                time.sleep(min(delay, 60))
                continue
            if response.status_code in (401, 403):
                raise OpenAQError(f"OpenAQ authentication/permission failed (HTTP {response.status_code}); check the key and account access")
            if response.status_code >= 400:
                raise OpenAQError(f"OpenAQ returned HTTP {response.status_code}: {response.text[:500]}")
            try:
                payload = response.json()
            except requests.JSONDecodeError as exc:
                raise OpenAQError("OpenAQ returned invalid JSON") from exc
            if not isinstance(payload, dict):
                raise OpenAQError("OpenAQ response was not a JSON object")
            return payload, response.content
        raise OpenAQError("OpenAQ request failed unexpectedly")

    def iter_results(self, path: str, params: dict[str, Any] | None = None, page_size: int = 100):
        page = 1
        while True:
            query = dict(params or {})
            query.update({"limit": page_size, "page": page})
            payload, raw = self.get_page(path, query)
            results = payload.get("results", [])
            yield page, payload, raw
            if not results or len(results) < page_size:
                break
            found = payload.get("meta", {}).get("found")
            if isinstance(found, int) and page * page_size >= found:
                break
            page += 1


def save_raw_page(raw: bytes, output_dir: Path, label: str, page: int) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    destination = output_dir / f"{label}_page-{page:04d}.json"
    destination.write_bytes(raw)
    return destination

