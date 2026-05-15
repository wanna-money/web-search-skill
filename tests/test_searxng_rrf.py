"""Reciprocal-rank-fusion tests for scripts.engines.searxng._rrf.

RRF is load-bearing for multi-engine search, so we verify:
  - score formula: sum over lists of 1/(k + rank + 1) with k=60
  - dedup by URL: same URL appearing in multiple lists accumulates score
  - longest-snippet-wins when deduplicating
  - ordering: highest cumulative score first
  - limit cap applied
"""

from __future__ import annotations

import pytest

from scripts.engines.searxng import _rrf


def _mk(url: str, title: str = "t", snippet: str = "s") -> dict:
    return {"title": title, "url": url, "snippet": snippet, "score": None, "published": None}


def test_single_list_preserves_order():
    lst = [_mk("https://a"), _mk("https://b"), _mk("https://c")]
    merged = _rrf([lst], limit=10)
    assert [r["url"] for r in merged] == ["https://a", "https://b", "https://c"]


def test_rrf_score_formula_default_k():
    # Single list, 2 docs → scores are 1/(60+1)=1/61 and 1/(60+2)=1/62.
    # _rrf rounds scores to 6 decimals, so compare with absolute tolerance.
    lst = [_mk("https://a"), _mk("https://b")]
    merged = _rrf([lst], limit=10)
    assert merged[0]["score"] == pytest.approx(1 / 61, abs=1e-6)
    assert merged[1]["score"] == pytest.approx(1 / 62, abs=1e-6)


def test_dedup_sums_scores_across_lists():
    # Same URL at rank 0 in both lists → score = 2 * 1/61
    a = [_mk("https://shared"), _mk("https://a-only")]
    b = [_mk("https://shared"), _mk("https://b-only")]
    merged = _rrf([a, b], limit=10)
    shared = next(r for r in merged if r["url"] == "https://shared")
    assert shared["score"] == pytest.approx(2 / 61, abs=1e-6)
    # shared dominates since it gets both lists' top-rank contribution
    assert merged[0]["url"] == "https://shared"


def test_dedup_keeps_longest_snippet():
    a = [_mk("https://x", snippet="short")]
    b = [_mk("https://x", snippet="a much longer snippet wins")]
    merged = _rrf([a, b], limit=10)
    assert len(merged) == 1
    assert merged[0]["snippet"] == "a much longer snippet wins"


def test_ordering_by_cumulative_score():
    # doc2 at rank 1 twice → 2 * 1/62 ≈ 0.0322 > doc1 at rank 0 once → 1/61 ≈ 0.0164
    a = [_mk("https://doc1"), _mk("https://doc2")]
    b = [_mk("https://filler"), _mk("https://doc2")]
    merged = _rrf([a, b], limit=10)
    assert merged[0]["url"] == "https://doc2"


def test_limit_caps_output():
    lst = [_mk(f"https://{i}") for i in range(20)]
    merged = _rrf([lst], limit=5)
    assert len(merged) == 5


def test_missing_url_skipped():
    lst = [_mk(""), _mk("https://ok")]
    merged = _rrf([lst], limit=10)
    assert len(merged) == 1
    assert merged[0]["url"] == "https://ok"


def test_custom_k():
    lst = [_mk("https://a")]
    merged = _rrf([lst], k=1, limit=10)
    # score = 1/(1+0+1) = 0.5
    assert merged[0]["score"] == pytest.approx(0.5, rel=1e-6)


def test_empty_input_yields_empty_output():
    assert _rrf([], limit=10) == []
    assert _rrf([[]], limit=10) == []


def test_rrf_tolerates_none_snippet():
    """Regression: a remote SearXNG instance can return `content: null`
    (→ snippet: None in our dict). The dedup `len(...) > len(...)`
    comparison previously crashed with TypeError; coerce None to "" so the
    fusion still runs."""
    a = [{"url": "https://x", "snippet": None, "title": "t", "score": None, "published": None}]
    b = [{"url": "https://x", "snippet": "longer", "title": "t", "score": None, "published": None}]
    merged = _rrf([a, b], limit=10)
    assert len(merged) == 1
    # Longest snippet (the non-None one) wins.
    assert merged[0]["snippet"] == "longer"


def test_rrf_both_none_snippet_does_not_crash():
    a = [{"url": "https://x", "snippet": None, "title": "t"}]
    b = [{"url": "https://x", "snippet": None, "title": "t"}]
    merged = _rrf([a, b], limit=10)
    assert len(merged) == 1
