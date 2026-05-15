"""Engine scraper tests — monkeypatch scripts._http.get to return static
HTML fixtures, then assert the engine extracts the right result schema.

These tests are the canary for selector drift: when an engine upstream changes
its layout, the fixture stops matching and this test fails, which is our cue
to update scripts/engines/*.py.
"""

from __future__ import annotations

from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


class FakeResponse:
    """Minimal drop-in for the subset of httpx.Response the engines touch."""

    def __init__(self, text: str, status_code: int = 200):
        self._text = text
        self.status_code = status_code
        self.content = text.encode("utf-8")
        self.encoding = "utf-8"
        self.headers = {"content-type": "text/html; charset=utf-8"}

    @property
    def text(self) -> str:
        return self._text

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"fake http {self.status_code}")


def _install_fake_get(monkeypatch, module, fixture_name: str):
    """Patch the `get` and `text_of` symbols bound inside the engine module."""
    html = (FIXTURES / fixture_name).read_text(encoding="utf-8")

    def fake_get(url, params=None, **_):
        return FakeResponse(html)

    monkeypatch.setattr(module, "get", fake_get)
    monkeypatch.setattr(module, "text_of", lambda resp: resp.text, raising=False)


# ---------- DuckDuckGo ----------

def test_duckduckgo_parses_fixture(monkeypatch):
    from scripts.engines import duckduckgo

    _install_fake_get(monkeypatch, duckduckgo, "duckduckgo.html")
    results = duckduckgo.search("anything", limit=10)

    # Fixture has 4 div.result entries: 3 with anchors (kept), 1 with no anchor (skipped).
    assert len(results) == 3
    urls = [r["url"] for r in results]
    assert "https://docs.example.com/guide" in urls  # uddg= unwrapped
    assert "https://blog.example.org/post-1" in urls
    assert "https://example.net" in urls

    for r in results:
        assert set(r.keys()) == {"title", "url", "snippet", "score", "published"}
        assert r["url"].startswith("http")
        assert r["score"] is None
        assert r["published"] is None


def test_duckduckgo_limit_respected(monkeypatch):
    from scripts.engines import duckduckgo

    _install_fake_get(monkeypatch, duckduckgo, "duckduckgo.html")
    results = duckduckgo.search("anything", limit=1)
    assert len(results) == 1


# ---------- Bing ----------

def test_bing_parses_fixture(monkeypatch):
    from scripts.engines import bing

    _install_fake_get(monkeypatch, bing, "bing.html")
    results = bing.search("anything", limit=10)

    # 3 li.b_algo: 1 ck/a redirect, 1 direct, 1 with javascript: (filtered)
    assert len(results) == 2
    urls = [r["url"] for r in results]
    assert "https://docs.example.com/bing-result" in urls  # ck/a u=a1<b64> unwrapped
    assert "https://blog.example.org/post-2" in urls

    first = next(r for r in results if r["url"] == "https://docs.example.com/bing-result")
    assert "Example documentation" in first["snippet"]


# ---------- Brave ----------

def test_brave_parses_fixture(monkeypatch):
    from scripts.engines import brave

    _install_fake_get(monkeypatch, brave, "brave.html")
    results = brave.search("anything", limit=10)

    # 3 div.snippet entries: 2 external, 1 self-link (brave.com filtered)
    assert len(results) == 2
    urls = [r["url"] for r in results]
    assert "https://docs.example.com/brave-1" in urls
    assert "https://wiki.example.org/article" in urls
    assert not any("brave.com" in u for u in urls)


# ---------- Baidu ----------

def test_baidu_parses_fixture(monkeypatch):
    from scripts.engines import baidu

    _install_fake_get(monkeypatch, baidu, "baidu.html")
    results = baidu.search("测试", limit=10)

    urls = [r["url"] for r in results]
    # Real Baidu /link?url=SHORTCODE redirects via 302. We intentionally
    # keep the wrapper so follow_redirects resolves the real target at
    # fetch time — the short-code itself isn't a usable URL.
    assert any("baidu.com/link" in u for u in urls)
    assert "https://zhidao.example.com/q/123" in urls
    assert "https://docs.example.org/guide" in urls


# ---------- Sogou ----------

def test_sogou_parses_fixture(monkeypatch):
    from scripts.engines import sogou

    _install_fake_get(monkeypatch, sogou, "sogou.html")
    results = sogou.search("测试", limit=10)

    urls = [r["url"] for r in results]
    # Relative /link?url=... gets prefixed with https://www.sogou.com
    assert any(u.startswith("https://www.sogou.com/link") for u in urls)
    assert "https://zhihu.example.com/answer/42" in urls
    assert "https://news.example.org/story" in urls
    assert not any(u.startswith("javascript:") for u in urls)


# ---------- status propagation ----------

def test_raises_on_http_error(monkeypatch):
    from scripts.engines import duckduckgo

    def fake_get(url, params=None, **_):
        return FakeResponse("", status_code=503)

    monkeypatch.setattr(duckduckgo, "get", fake_get)
    monkeypatch.setattr(duckduckgo, "text_of", lambda resp: resp.text, raising=False)

    with pytest.raises(RuntimeError):
        duckduckgo.search("x", limit=5)


# ---------- bing_api JSON-shape tolerance ----------

class _JsonResp:
    """Minimal stand-in for an httpx.Response carrying JSON."""

    def __init__(self, payload, status_code: int = 200):
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"fake http {self.status_code}")

    def json(self):
        return self._payload


def test_bing_api_tolerates_null_value(monkeypatch):
    """Regression: Bing v7 returns `{"webPages": {"value": null}}` on a
    transient backend hiccup. Previously `(... or {}).get("value", [])`
    returned None (because the *key* was present), and the next slice
    crashed with TypeError. Coerce to []."""
    from scripts.engines import bing_api

    monkeypatch.setenv("BING_SEARCH_V7_KEY", "fake")
    monkeypatch.setattr(bing_api, "get", lambda *a, **k: _JsonResp({"webPages": {"value": None}}))
    out = bing_api.search("anything", limit=5)
    assert out == []


def test_bing_api_tolerates_null_webpages(monkeypatch):
    """Regression: Bing v7 returns `{"webPages": null}` when there are no
    web results (only news/images matched). Must not crash."""
    from scripts.engines import bing_api

    monkeypatch.setenv("BING_SEARCH_V7_KEY", "fake")
    monkeypatch.setattr(bing_api, "get", lambda *a, **k: _JsonResp({"webPages": None}))
    out = bing_api.search("anything", limit=5)
    assert out == []


def test_bing_api_parses_well_formed_payload(monkeypatch):
    """Sanity: a normal Bing v7 webPages payload parses to the expected
    dict shape so the None-coercion regressions above don't regress
    happy-path parsing."""
    from scripts.engines import bing_api

    payload = {
        "webPages": {
            "value": [
                {
                    "name": "Example",
                    "url": "https://example.com",
                    "snippet": "an example page",
                    "dateLastCrawled": "2026-04-01T00:00:00Z",
                }
            ]
        }
    }
    monkeypatch.setenv("BING_SEARCH_V7_KEY", "fake")
    monkeypatch.setattr(bing_api, "get", lambda *a, **k: _JsonResp(payload))
    out = bing_api.search("anything", limit=5)
    assert len(out) == 1
    assert out[0]["url"] == "https://example.com"
    assert out[0]["title"] == "Example"
    assert out[0]["published"] == "2026-04-01T00:00:00Z"


def test_bing_api_missing_key_raises(monkeypatch):
    """`bing_api` should raise MissingKeyError (not crash with KeyError)
    when BING_SEARCH_V7_KEY is absent — this lets the dispatcher's
    fallback chain take over cleanly."""
    from scripts.engines import bing_api

    monkeypatch.delenv("BING_SEARCH_V7_KEY", raising=False)
    with pytest.raises(bing_api.MissingKeyError):
        bing_api.search("x", limit=5)


# ---------- searxng remote JSON-shape tolerance ----------

def test_searxng_remote_tolerates_null_results(monkeypatch):
    """Regression: a remote SearXNG instance can serve `{"results": null}`
    on an empty-result query. `data.get("results", [])[:limit]` would then
    crash with TypeError because the *key* is present and the default is
    bypassed. Coerce to [] with `or []`."""
    from scripts.engines import searxng

    monkeypatch.setattr(searxng, "get", lambda *a, **k: _JsonResp({"results": None}))
    out = searxng._searxng_remote("q", limit=5, url="https://fake.local")
    assert out == []


def test_searxng_remote_tolerates_missing_results_key(monkeypatch):
    """Sanity: a missing `results` key (degenerate response) also yields
    an empty list rather than crashing."""
    from scripts.engines import searxng

    monkeypatch.setattr(searxng, "get", lambda *a, **k: _JsonResp({}))
    out = searxng._searxng_remote("q", limit=5, url="https://fake.local")
    assert out == []


def test_searxng_remote_parses_well_formed_payload(monkeypatch):
    """Sanity: a normal SearXNG payload parses to the engine schema so
    the None-coercion regressions above don't regress happy-path parsing."""
    from scripts.engines import searxng

    payload = {
        "results": [
            {
                "title": "Example",
                "url": "https://example.com",
                "content": "snippet text",
                "score": 0.42,
                "publishedDate": None,
            }
        ]
    }
    monkeypatch.setattr(searxng, "get", lambda *a, **k: _JsonResp(payload))
    out = searxng._searxng_remote("q", limit=5, url="https://fake.local")
    assert len(out) == 1
    assert out[0]["url"] == "https://example.com"
    assert out[0]["snippet"] == "snippet text"
    assert out[0]["score"] == 0.42
