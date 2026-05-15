"""Tests for scripts.search dispatch — engine resolution, fallback chain,
and unknown-engine error."""

from __future__ import annotations

import sys
import types

import pytest

from scripts import search as search_mod
from scripts.search import _resolve_engine, search


# ---------- _resolve_engine ----------

def test_resolve_engine_explicit_name():
    assert _resolve_engine("bing", "anything") == "bing"
    assert _resolve_engine("brave", "anything") == "brave"


def test_resolve_engine_auto_english_picks_duckduckgo():
    assert _resolve_engine("auto", "hello world") == "duckduckgo"


def test_resolve_engine_auto_chinese_picks_baidu():
    assert _resolve_engine("auto", "搜索引擎") == "baidu"


def test_resolve_engine_unknown_raises():
    with pytest.raises(ValueError):
        _resolve_engine("googletron", "x")


# ---------- fallback chain ----------

def _fake_engine_module(modname: str, results: list[dict]):
    """Build a fake module with a .search() that returns the given list."""
    mod = types.ModuleType(modname)

    def fake_search(query, *, limit=10, **_):
        return list(results)

    mod.search = fake_search  # type: ignore[attr-defined]
    return mod


def _install_engines(monkeypatch, mapping: dict[str, list[dict]]):
    """Replace sys.modules entries so importlib.import_module returns fakes."""
    for name, results in mapping.items():
        full = search_mod.ENGINES[name]
        monkeypatch.setitem(sys.modules, full, _fake_engine_module(full, results))


def test_search_returns_primary_when_nonempty(monkeypatch):
    hit = {"title": "t", "url": "https://ok", "snippet": "", "score": None, "published": None}
    _install_engines(monkeypatch, {"duckduckgo": [hit]})
    out = search("hello world", engine="duckduckgo", limit=5)
    assert out == [hit]


def test_search_english_fallback_fires_when_primary_empty(monkeypatch):
    fallback_hit = {"title": "fb", "url": "https://fb", "snippet": "", "score": None, "published": None}
    _install_engines(
        monkeypatch,
        {"duckduckgo": [], "bing": [fallback_hit], "brave": []},
    )
    out = search("hello world", engine="duckduckgo", limit=5)
    assert out == [fallback_hit]


def test_search_chinese_fallback_uses_cn_chain(monkeypatch):
    cn_hit = {"title": "c", "url": "https://cn", "snippet": "", "score": None, "published": None}
    _install_engines(
        monkeypatch,
        {"baidu": [], "sogou": [cn_hit], "bing": []},
    )
    out = search("搜索引擎", engine="auto", limit=5)
    assert out == [cn_hit]


def test_search_returns_empty_when_all_engines_empty(monkeypatch):
    _install_engines(
        monkeypatch,
        {"duckduckgo": [], "bing": [], "brave": []},
    )
    out = search("hello world", engine="duckduckgo", limit=5)
    assert out == []


def test_search_skips_engine_that_raises(monkeypatch):
    hit = {"title": "ok", "url": "https://ok", "snippet": "", "score": None, "published": None}
    primary = _fake_engine_module(search_mod.ENGINES["duckduckgo"], [])
    raising = types.ModuleType(search_mod.ENGINES["bing"])

    def boom(q, **_):
        raise RuntimeError("network down")

    raising.search = boom  # type: ignore[attr-defined]
    healthy = _fake_engine_module(search_mod.ENGINES["brave"], [hit])

    monkeypatch.setitem(sys.modules, search_mod.ENGINES["duckduckgo"], primary)
    monkeypatch.setitem(sys.modules, search_mod.ENGINES["bing"], raising)
    monkeypatch.setitem(sys.modules, search_mod.ENGINES["brave"], healthy)

    out = search("hello world", engine="duckduckgo", limit=5)
    assert out == [hit]


def test_search_primary_raise_triggers_fallback(monkeypatch):
    """Regression: when the chosen engine raises (network down, parse error,
    anti-bot block), search() must treat that as 'primary failed' and fall
    through to the same fallback chain that handles primary-empty results.
    Previously the exception bubbled out of search() and the caller never
    saw the working backups."""
    hit = {"title": "fb", "url": "https://fb", "snippet": "", "score": None, "published": None}
    raising_primary = types.ModuleType(search_mod.ENGINES["duckduckgo"])

    def boom(q, **_):
        raise RuntimeError("primary network down")

    raising_primary.search = boom  # type: ignore[attr-defined]
    healthy_fallback = _fake_engine_module(search_mod.ENGINES["bing"], [hit])

    monkeypatch.setitem(sys.modules, search_mod.ENGINES["duckduckgo"], raising_primary)
    monkeypatch.setitem(sys.modules, search_mod.ENGINES["bing"], healthy_fallback)

    out = search("hello world", engine="duckduckgo", limit=5)
    assert out == [hit]


def test_search_primary_raise_with_all_fallbacks_failing_returns_empty(monkeypatch):
    """If primary AND every fallback raises/returns empty, search() must
    return [] cleanly (no exception bubbling)."""
    raising = types.ModuleType("raising")

    def boom(q, **_):
        raise RuntimeError("everything is down")

    raising.search = boom  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, search_mod.ENGINES["duckduckgo"], raising)
    monkeypatch.setitem(sys.modules, search_mod.ENGINES["bing"], raising)
    monkeypatch.setitem(sys.modules, search_mod.ENGINES["brave"], raising)

    out = search("hello world", engine="duckduckgo", limit=5)
    assert out == []
