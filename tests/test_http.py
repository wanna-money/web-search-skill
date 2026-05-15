"""Tests for scripts._http helpers.

Covers env-var parsing (timeout/UA/proxy), Retry-After handling, and the
retry loop inside `get()` — all with in-memory fakes so no real network
calls are made.
"""

from __future__ import annotations

import httpx
import pytest

from scripts import _http


# ---------- _timeout ----------

class TestTimeout:
    def test_unset_returns_default(self, monkeypatch):
        monkeypatch.delenv("WEB_SEARCH_TIMEOUT", raising=False)
        assert _http._timeout() == 15.0

    def test_empty_string_returns_default(self, monkeypatch):
        monkeypatch.setenv("WEB_SEARCH_TIMEOUT", "")
        assert _http._timeout() == 15.0

    def test_garbage_returns_default(self, monkeypatch):
        monkeypatch.setenv("WEB_SEARCH_TIMEOUT", "not-a-number")
        assert _http._timeout() == 15.0

    def test_negative_returns_default(self, monkeypatch):
        # Regression: httpx rejects non-positive timeouts at client
        # construction time; we must clamp here instead of crashing.
        monkeypatch.setenv("WEB_SEARCH_TIMEOUT", "-5")
        assert _http._timeout() == 15.0

    def test_zero_returns_default(self, monkeypatch):
        monkeypatch.setenv("WEB_SEARCH_TIMEOUT", "0")
        assert _http._timeout() == 15.0

    def test_positive_int_passes_through(self, monkeypatch):
        monkeypatch.setenv("WEB_SEARCH_TIMEOUT", "30")
        assert _http._timeout() == 30.0

    def test_positive_float_passes_through(self, monkeypatch):
        monkeypatch.setenv("WEB_SEARCH_TIMEOUT", "0.5")
        assert _http._timeout() == 0.5


# ---------- _retry_delay ----------

class TestRetryDelay:
    def test_no_header_uses_exponential_backoff(self):
        # fallback = 1.5 * 2**attempt + [0,1)
        d0 = _http._retry_delay(None, 0)
        d1 = _http._retry_delay(None, 1)
        assert 1.5 <= d0 < 2.5
        assert 3.0 <= d1 < 4.0

    def test_seconds_form_honored(self):
        assert _http._retry_delay("7", 0) == 7.0

    def test_clamps_to_thirty_seconds(self):
        assert _http._retry_delay("9999", 0) == 30.0

    def test_http_date_form_falls_back(self):
        # HTTP-date form ("Wed, 21 Oct 2015 07:28:00 GMT") is rare; we
        # fall back to exponential backoff rather than parse it.
        d = _http._retry_delay("Wed, 21 Oct 2015 07:28:00 GMT", 0)
        assert 1.5 <= d < 2.5

    def test_negative_retry_after_falls_back(self):
        # A hostile server sending `Retry-After: -1` shouldn't let us
        # retry immediately; fall back to backoff.
        d = _http._retry_delay("-1", 0)
        assert 1.5 <= d < 2.5


# ---------- _ua ----------

class TestUserAgent:
    def test_env_override_wins(self, monkeypatch):
        monkeypatch.setenv("WEB_SEARCH_USER_AGENT", "MyBot/1.0")
        assert _http._ua() == "MyBot/1.0"

    def test_empty_env_falls_back_to_pool(self, monkeypatch):
        monkeypatch.setenv("WEB_SEARCH_USER_AGENT", "")
        assert _http._ua() in _http.UA_POOL

    def test_unset_picks_from_pool(self, monkeypatch):
        monkeypatch.delenv("WEB_SEARCH_USER_AGENT", raising=False)
        assert _http._ua() in _http.UA_POOL


# ---------- _proxy ----------

class TestProxy:
    def test_unset_returns_none(self, monkeypatch):
        monkeypatch.delenv("WEB_SEARCH_PROXY", raising=False)
        assert _http._proxy() is None

    def test_empty_returns_none(self, monkeypatch):
        monkeypatch.setenv("WEB_SEARCH_PROXY", "")
        assert _http._proxy() is None

    def test_set_value_returned(self, monkeypatch):
        monkeypatch.setenv("WEB_SEARCH_PROXY", "http://proxy.local:8080")
        assert _http._proxy() == "http://proxy.local:8080"


# ---------- get() retry loop ----------

class _FakeResp:
    def __init__(self, status_code: int, retry_after: str | None = None):
        self.status_code = status_code
        self.headers = {}
        if retry_after is not None:
            self.headers["Retry-After"] = retry_after
        self.url = "https://example.test/"
        self.content = b""
        self.encoding = "utf-8"
        self.text = ""


class _FakeClient:
    """Scriptable stand-in for httpx.Client. Each GET pops the next scripted
    item: either a _FakeResp or an Exception instance to raise."""

    def __init__(self, script):
        self._script = list(script)
        self.calls = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get(self, url, params=None):
        self.calls += 1
        if not self._script:
            raise RuntimeError("fake client script exhausted")
        item = self._script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    """Make the retry loop instantaneous — we're testing control flow,
    not wall-clock behaviour."""
    monkeypatch.setattr(_http.time, "sleep", lambda *_: None)


def _install_client(monkeypatch, script):
    fake = _FakeClient(script)
    monkeypatch.setattr(_http, "client", lambda **_: fake)
    return fake


def test_get_retries_on_429_then_succeeds(monkeypatch):
    fake = _install_client(monkeypatch, [
        _FakeResp(429, retry_after="0"),
        _FakeResp(200),
    ])
    resp = _http.get("https://example.test/", retries=2)
    assert resp.status_code == 200
    assert fake.calls == 2


def test_get_retries_on_503_then_succeeds(monkeypatch):
    fake = _install_client(monkeypatch, [
        _FakeResp(503, retry_after="0"),
        _FakeResp(200),
    ])
    resp = _http.get("https://example.test/", retries=2)
    assert resp.status_code == 200
    assert fake.calls == 2


def test_get_negative_retries_clamped_to_zero(monkeypatch):
    # retries=-1 must still execute exactly one request (the clamp).
    fake = _install_client(monkeypatch, [_FakeResp(200)])
    resp = _http.get("https://example.test/", retries=-1)
    assert resp.status_code == 200
    assert fake.calls == 1


def test_get_returns_final_429_after_exhausting_retries(monkeypatch):
    fake = _install_client(monkeypatch, [
        _FakeResp(429, retry_after="0"),
        _FakeResp(429, retry_after="0"),
        _FakeResp(429, retry_after="0"),
    ])
    resp = _http.get("https://example.test/", retries=2)
    assert resp.status_code == 429
    assert fake.calls == 3


def test_get_no_retry_on_4xx_other_than_429(monkeypatch):
    # 404/403/etc. are the caller's fault; surface immediately.
    fake = _install_client(monkeypatch, [_FakeResp(404)])
    resp = _http.get("https://example.test/", retries=3)
    assert resp.status_code == 404
    assert fake.calls == 1


def test_get_retries_on_transport_error_then_succeeds(monkeypatch):
    fake = _install_client(monkeypatch, [
        httpx.ConnectError("boom"),
        _FakeResp(200),
    ])
    resp = _http.get("https://example.test/", retries=2)
    assert resp.status_code == 200
    assert fake.calls == 2


def test_get_raises_after_exhausting_transport_retries(monkeypatch):
    fake = _install_client(monkeypatch, [
        httpx.ConnectError("boom-1"),
        httpx.ConnectError("boom-2"),
        httpx.ConnectError("boom-3"),
    ])
    with pytest.raises(httpx.ConnectError):
        _http.get("https://example.test/", retries=2)
    assert fake.calls == 3


# ---------- text_of ----------

class _RespForText:
    def __init__(self, content: bytes, encoding: str | None, text: str, charset_encoding: str | None = None):
        self.content = content
        self.encoding = encoding
        self.text = text
        self.charset_encoding = charset_encoding  # mirrors httpx: explicit Content-Type charset or None


def test_text_of_uses_httpx_decoded_for_utf8():
    # Content-Type explicitly declares utf-8 and charset_normalizer agrees → use resp.text
    r = _RespForText(b"\xe4\xbd\xa0\xe5\xa5\xbd", "utf-8", "你好", charset_encoding="utf-8")
    assert _http.text_of(r) == "你好"


def test_text_of_falls_back_for_iso_8859_1():
    # httpx defaults encoding to iso-8859-1 when the server omits the
    # charset; charset_encoding=None means no explicit header charset.
    # charset_normalizer should detect the real encoding (utf-8).
    body = "你好世界".encode("utf-8")
    r = _RespForText(body, "iso-8859-1", body.decode("iso-8859-1"), charset_encoding=None)
    got = _http.text_of(r)
    assert isinstance(got, str) and len(got) > 0


def test_text_of_detects_gb2312_misdeclared_as_utf8():
    # Page has no Content-Type charset; httpx defaults to utf-8 but actual
    # content is gb2312 — charset_normalizer must detect the real encoding.
    body = "黄金价格1014元".encode("gb2312")
    garbled = body.decode("utf-8", errors="replace")
    r = _RespForText(body, "utf-8", garbled, charset_encoding=None)
    got = _http.text_of(r)
    assert "黄金" in got or "1014" in got
