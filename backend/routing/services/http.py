"""A tiny shared HTTP session with retries for transient upstream failures."""
from __future__ import annotations

import logging
import time

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

_session = requests.Session()
RETRY_STATUSES = {429, 500, 502, 503, 504}


def get_json(url: str, params: dict | None = None, *, timeout: float = 20, retries: int = 2) -> object:
    """GET `url` and decode JSON. Retries 429/5xx with exponential backoff; raises requests errors."""
    headers = {"User-Agent": settings.HTTP_USER_AGENT, "Accept": "application/json"}
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            resp = _session.get(url, params=params, headers=headers, timeout=timeout)
            if resp.status_code in RETRY_STATUSES and attempt < retries:
                time.sleep(0.6 * (2**attempt))
                continue
            resp.raise_for_status()
            return resp.json()
        except (requests.ConnectionError, requests.Timeout) as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(0.6 * (2**attempt))
                continue
            raise
    raise last_exc  # pragma: no cover - loop always returns or raises
