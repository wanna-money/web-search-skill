"""Live network smoke tests.

These tests hit the real public endpoints (DuckDuckGo, Bing, Brave, Baidu,
Sogou, plus real article URLs) to verify the engines still work end-to-end.
They are OFF by default because:
  - they need network,
  - engines rate-limit / 403 periodically,
  - CI typically runs offline.

Enable with `WEB_SEARCH_LIVE=1 pytest tests/test_live.py` (or run the whole
suite with the env var set — the other tests stay offline either way).

Assertions are intentionally loose: we check that *something* comes back in
the right shape rather than asserting on specific titles/URLs, because
live SERPs change minute-to-minute. When an engine starts returning empty
here, that's the real-world signal to update its selectors.
"""

from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("WEB_SEARCH_LIVE") != "1",
    reason="live network tests disabled; set WEB_SEARCH_LIVE=1 to enable",
)

EN_QUERY = "python programming language"
CN_QUERY = "北京 天气"


def _assert_result_schema(r: dict) -> None:
    assert set(r.keys()) >= {"title", "url", "snippet", "score", "published"}
    assert isinstance(r["title"], str)
    assert isinstance(r["snippet"], str)
    assert r["url"].startswith("http"), r["url"]


# ---------- per-engine ----------

def test_live_duckduckgo():
    from scripts.engines import duckduckgo

    hits = duckduckgo.search(EN_QUERY, limit=5)
    assert hits, "duckduckgo returned zero results — selector drift?"
    for r in hits:
        _assert_result_schema(r)


def test_live_bing():
    from scripts.engines import bing

    hits = bing.search(EN_QUERY, limit=5)
    assert hits, "bing returned zero results"
    for r in hits:
        _assert_result_schema(r)


def test_live_brave():
    from scripts.engines import brave

    try:
        hits = brave.search(EN_QUERY, limit=5)
    except Exception as e:
        pytest.xfail(f"brave unreachable — likely blocked/timeout: {type(e).__name__}")
    if not hits:
        pytest.xfail("brave returned empty — likely transient 403")
    for r in hits:
        _assert_result_schema(r)
    assert not any("brave.com" in r["url"] for r in hits)


def test_live_baidu():
    from scripts.engines import baidu

    hits = baidu.search(CN_QUERY, limit=5)
    if not hits:
        pytest.xfail("baidu returned empty — CN network / anti-bot")
    for r in hits:
        _assert_result_schema(r)


def test_live_sogou():
    from scripts.engines import sogou

    hits = sogou.search(CN_QUERY, limit=5)
    if not hits:
        pytest.xfail("sogou returned empty — CN network / anti-bot")
    for r in hits:
        _assert_result_schema(r)


# ---------- dispatcher ----------

def test_live_search_auto_english():
    from scripts.search import search

    hits = search(EN_QUERY, engine="auto", limit=5)
    assert hits
    for r in hits:
        _assert_result_schema(r)


def test_live_search_auto_chinese():
    from scripts.search import search

    hits = search(CN_QUERY, engine="auto", limit=5)
    if not hits:
        pytest.xfail("CN search chain (baidu→sogou→bing) all empty")
    for r in hits:
        _assert_result_schema(r)


def test_live_search_noise_query_is_safe():
    """Nonsense query may yield empty list — must not crash."""
    from scripts.search import search

    hits = search("zxqvb-nonsense-" + os.urandom(4).hex(), engine="bing", limit=5)
    assert isinstance(hits, list)


# ---------- searxng local fanout ----------

def test_live_searxng_local_fanout():
    """With no SEARXNG_URL, searxng.search() falls back to in-tree engines
    (DDG+Bing+Brave for English) and RRF-merges."""
    os.environ.pop("SEARXNG_URL", None)
    from scripts.engines import searxng

    hits = searxng.search(EN_QUERY, limit=5)
    assert hits
    for r in hits:
        _assert_result_schema(r)
    # RRF populates a float score
    assert all(isinstance(r["score"], float) for r in hits)


# ---------- extract ----------

def test_live_extract_wikipedia():
    from scripts.extract import extract

    doc = extract("https://en.wikipedia.org/wiki/Python_(programming_language)")
    assert doc["status"] == 200
    assert doc["title"]
    assert len(doc["markdown"]) > 500
    assert "Python" in doc["markdown"]
    assert doc["final_url"].startswith("https://en.wikipedia.org/")


def test_live_extract_example_com():
    from scripts.extract import extract

    doc = extract("https://example.com/")
    assert doc["status"] == 200
    assert doc["final_url"].startswith("http")
    assert isinstance(doc["took_ms"], int)
    assert "metadata" in doc


# ---------- crawl ----------

def test_live_crawl_example_com():
    """example.com is the politest possible smoke target for the crawler."""
    from scripts.crawl import crawl

    result = crawl(
        "https://example.com/",
        mode="map",
        max_pages=3,
        max_depth=1,
        same_host=True,
        concurrency=2,
    )
    assert result["seed"] == "https://example.com/"
    assert result["mode"] == "map"
    assert len(result["pages"]) >= 1
    assert any("example.com" in p["url"] for p in result["pages"])


# ---------- answer ----------

def test_live_answer_grounded_response():
    from scripts.answer import answer

    result = answer("what is the capital of France?", top_k=3, engine="auto")
    assert set(result.keys()) == {"query", "answer", "citations", "took_ms"}
    assert isinstance(result["answer"], str)
    assert isinstance(result["citations"], list)
    if result["answer"]:
        for cite in result["citations"]:
            assert f"[{cite['n']}]" in result["answer"]
            assert cite["url"].startswith("http")
