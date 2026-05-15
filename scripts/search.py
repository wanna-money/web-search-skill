"""Multi-engine search dispatcher.

CLI:   python -m scripts.search "query" [--engine auto|duckduckgo|bing|brave|baidu|sogou|searxng|bing_api] [--limit 10] [--json]
Lib:   from scripts.search import search; search("query", engine="auto", limit=5)

The CLI and library API share a single `search()` function so there is only
one place to reason about behaviour.
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys
import time
from typing import Any

from scripts._parsing import is_chinese

ENGINES = {
    "duckduckgo": "scripts.engines.duckduckgo",
    "bing": "scripts.engines.bing",
    "brave": "scripts.engines.brave",
    "baidu": "scripts.engines.baidu",
    "sogou": "scripts.engines.sogou",
    "searxng": "scripts.engines.searxng",
    "bing_api": "scripts.engines.bing_api",
}


def _resolve_engine(name: str, query: str) -> str:
    if name != "auto":
        if name not in ENGINES:
            raise ValueError(f"unknown engine {name!r}. options: {sorted(ENGINES)}")
        return name
    return "baidu" if is_chinese(query) else "duckduckgo"


def search(query: str, *, engine: str = "auto", limit: int = 10, **kw: Any) -> list[dict]:
    """Run a single-engine search and return the normalized result list.

    When the chosen engine returns nothing (e.g. layout drift, transient
    block), fall back once to a sibling engine so the caller usually gets
    something rather than an empty list.
    """
    chosen = _resolve_engine(engine, query)
    # Primary engine failures (network down, parse error, anti-bot redirect)
    # should trigger the same fallback chain as primary-empty results —
    # otherwise a transient failure on the chosen engine raises out of
    # search() and the caller never sees the working backups. Log so
    # operators still see which engine drifted.
    try:
        mod = importlib.import_module(ENGINES[chosen])
        results: list[dict] = mod.search(query, limit=limit, **kw)
        if results:
            return results
    except Exception as exc:
        print(
            f"[search] primary engine {chosen!r} failed: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )

    fallbacks = ["bing", "brave", "duckduckgo"] if not is_chinese(query) else ["sogou", "bing"]
    for name in fallbacks:
        if name == chosen:
            continue
        try:
            alt_mod = importlib.import_module(ENGINES[name])
            alt = alt_mod.search(query, limit=limit, **kw)
            if alt:
                return alt
        except Exception as exc:
            # Fallback engines should never crash the caller — but silent
            # swallowing makes drift/rate-limit issues invisible. Log once
            # so operators can see which engine is misbehaving.
            print(f"[search] fallback engine {name!r} failed: {type(exc).__name__}: {exc}", file=sys.stderr)
            continue
    return []


def _envelope(query: str, engine: str, results: list[dict], took_ms: int) -> dict:
    return {"query": query, "engine": engine, "results": results, "took_ms": took_ms}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="search",
        description="Multi-engine web search. Returns JSON on --json, a plain table otherwise.",
    )
    parser.add_argument("query")
    parser.add_argument("--engine", default="auto", choices=["auto", *ENGINES])
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    chosen = _resolve_engine(args.engine, args.query)
    t0 = time.time()
    results = search(args.query, engine=args.engine, limit=args.limit)
    took_ms = int((time.time() - t0) * 1000)

    envelope = _envelope(args.query, chosen, results, took_ms)
    if args.json:
        json.dump(envelope, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
        return 0
    print(f"engine={chosen}  took={took_ms}ms  results={len(results)}")
    for i, r in enumerate(results, 1):
        print(f"\n[{i}] {r['title']}")
        print(f"    {r['url']}")
        if r.get("snippet"):
            print(f"    {r['snippet'][:200]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
