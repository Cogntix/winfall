"""One shared HTTP client for every model call. Keeping connections alive skips
a new TLS handshake on each turn and each transcription, which saves roughly
100 to 300 ms per call."""

from __future__ import annotations

import threading

import httpx

_lock = threading.Lock()
_client: httpx.Client | None = None

TIMEOUT = httpx.Timeout(60.0, connect=10.0)


def client() -> httpx.Client:
    global _client
    with _lock:
        if _client is None or _client.is_closed:
            _client = httpx.Client(
                timeout=TIMEOUT,
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10, keepalive_expiry=120),
                headers={"User-Agent": "WinFall/0.6"},
            )
        return _client


def warm(url: str) -> None:
    """Open the connection ahead of the first real request."""
    try:
        client().head(url, timeout=5)
    except Exception:
        pass
