"""Shared HTTP layer: realistic UA, retries, optional proxy, encoding sniffing.

Every engine and the extract/crawl tools call into here so behaviour stays
consistent (one place to fix when a site adds Cloudflare, one place to wire
proxies, one place to adjust the timeout budget).
"""

from __future__ import annotations

import os
import random
import time
from typing import Any

import httpx

DEFAULT_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
# A small UA pool — some engines shadowban a single UA after a few hundred
# queries. Rotation buys breathing room without needing a full proxy farm.
UA_POOL = [
    DEFAULT_UA,
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
]


def _ua() -> str:
    return os.environ.get("WEB_SEARCH_USER_AGENT") or random.choice(UA_POOL)


def _timeout() -> float:
    raw = os.environ.get("WEB_SEARCH_TIMEOUT")
    if not raw:
        return 15.0
    try:
        val = float(raw)
    except ValueError:
        return 15.0
    # httpx rejects non-positive timeouts at client construction time —
    # silently falling back to the default is far less surprising than
    # crashing every request just because someone typed `-5` by mistake.
    if val <= 0:
        return 15.0
    return val


def _proxy() -> str | None:
    return os.environ.get("WEB_SEARCH_PROXY") or None


def client(*, follow_redirects: bool = True, headers: dict[str, str] | None = None) -> httpx.Client:
    """A pre-configured httpx client. Callers should `with client() as c:`."""
    base_headers = {
        "User-Agent": _ua(),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8,zh;q=0.7",
    }
    if headers:
        base_headers.update(headers)
    proxy = _proxy()
    return httpx.Client(
        headers=base_headers,
        timeout=_timeout(),
        follow_redirects=follow_redirects,
        proxy=proxy,
        http2=True,
    )


def get(
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    retries: int = 2,
) -> httpx.Response:
    """GET with bounded exponential backoff. Raises on the final failure.

    Respects `Retry-After` on 429/503 (clamped to 30s to avoid a hostile
    server stalling us indefinitely). A negative `retries` is clamped to 0
    so the function always executes the request at least once and the
    return-type guarantee holds.
    """
    retries = max(0, retries)
    last_exc: Exception | None = None
    with client(headers=headers) as c:
        for attempt in range(retries + 1):
            try:
                resp = c.get(url, params=params)
                # 429/503: back off and retry. 4xx other than 429 are usually
                # the caller's fault — surface them immediately.
                if resp.status_code in (429, 503) and attempt < retries:
                    time.sleep(_retry_delay(resp.headers.get("Retry-After"), attempt))
                    continue
                return resp
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                if attempt >= retries:
                    raise
                time.sleep(1.0 * (2**attempt))
    raise RuntimeError(f"unreachable: {last_exc}")


def _retry_delay(retry_after: str | None, attempt: int) -> float:
    """Honour Retry-After (seconds form only — HTTP-date form is rare
    enough that falling back to exponential backoff is fine). Clamp to
    30s so a hostile server can't stall us indefinitely."""
    fallback = 1.5 * (2**attempt) + random.random()
    if not retry_after:
        return fallback
    try:
        delay = float(retry_after)
    except ValueError:
        return fallback
    if delay < 0:
        return fallback
    return min(delay, 30.0)


def text_of(resp: httpx.Response) -> str:
    """Return decoded body. httpx already does encoding detection; we just
    fall back to charset-normalizer for the long tail of mis-declared pages."""
    # httpx defaults to "utf-8" when the Content-Type header has no charset
    # parameter — even when the HTML <meta> tag declares something different
    # (e.g. gb2312). resp.charset_encoding is None in that case, so we can't
    # trust resp.encoding blindly. Always run charset_normalizer and prefer
    # its result unless the Content-Type header explicitly declared a charset
    # that matches what charset_normalizer also detected.
    charset_from_header = resp.charset_encoding  # None when header has no charset
    try:
        from charset_normalizer import from_bytes  # type: ignore

        best = from_bytes(resp.content).best()
        if best is not None:
            detected = best.encoding.lower().replace("-", "")
            declared = (charset_from_header or "").lower().replace("-", "")
            if declared and detected == declared:
                return resp.text
            return str(best)
    except Exception:
        pass
    return resp.text
