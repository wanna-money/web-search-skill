"""Multi-engine aggregator à la SearXNG.

Two modes:

1. If `SEARXNG_URL` is set, we hit a real SearXNG instance's JSON API and
   just reshape the response. This is the preferred path — SearXNG already
   solves rate-limiting, UA rotation, and parsing.
2. Otherwise we fan out to our own in-tree engines (duckduckgo + bing +
   brave for non-CN; baidu + sogou + bing for CN) in parallel and merge by
   reciprocal-rank-fusion (RRF). This keeps the skill functional with zero
   external dependencies.

RRF is a deliberately simple fusion — score_i = sum over lists of 1/(k+rank)
with k=60. It's the method used by Elasticsearch and most retrieval libraries
because it doesn't require calibrated engine scores, just ranks.
"""

from __future__ import annotations

import concurrent.futures as cf
import os
import sys
from typing import Callable

from scripts._http import get
from scripts._parsing import is_chinese


def _searxng_remote(query: str, *, limit: int, url: str) -> list[dict]:
    resp = get(
        url.rstrip("/") + "/search",
        params={"q": query, "format": "json", "categories": "general"},
    )
    resp.raise_for_status()
    data = resp.json()
    # `results` can legitimately be `null` on an empty-result query —
    # `data.get("results", [])` only swaps in `[]` when the *key* is
    # missing, so an explicit None still slips through and crashes the
    # `[:limit]` slice. Coerce to [] with `or []`.
    items = data.get("results") or []
    out: list[dict] = []
    for item in items[:limit]:
        out.append(
            {
                "title": item.get("title") or "",
                "url": item.get("url") or "",
                "snippet": item.get("content") or "",
                "score": item.get("score"),
                "published": item.get("publishedDate"),
            }
        )
    return out


def _rrf(ranked_lists: list[list[dict]], *, k: int = 60, limit: int = 10) -> list[dict]:
    """Reciprocal-rank-fusion. Deduplicates by URL."""
    scores: dict[str, float] = {}
    doc_by_url: dict[str, dict] = {}
    for results in ranked_lists:
        for rank, item in enumerate(results):
            url = item.get("url")
            if not url:
                continue
            scores[url] = scores.get(url, 0.0) + 1.0 / (k + rank + 1)
            # Coerce snippet to "" — a remote SearXNG instance (or a future
            # engine that forgets to normalize) can pass `snippet: None`,
            # which crashes the `len(...) > len(...)` comparison below.
            new_snip = item.get("snippet") or ""
            if url not in doc_by_url or len(new_snip) > len(
                doc_by_url[url].get("snippet") or ""
            ):
                doc_by_url[url] = item
    ordered = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    merged: list[dict] = []
    for url, score in ordered[:limit]:
        item = dict(doc_by_url[url])
        item["score"] = round(score, 6)
        merged.append(item)
    return merged


def _local_fanout(query: str, *, limit: int) -> list[dict]:
    from scripts.engines import baidu, bing, brave, duckduckgo, sogou

    picks: list[Callable[..., list[dict]]]
    if is_chinese(query):
        picks = [baidu.search, sogou.search, bing.search]
    else:
        picks = [duckduckgo.search, bing.search, brave.search]

    results: list[list[dict]] = []
    with cf.ThreadPoolExecutor(max_workers=len(picks)) as pool:
        futures = {pool.submit(fn, query, limit=limit): fn.__module__ for fn in picks}
        for fut in cf.as_completed(futures):
            engine = futures[fut]
            try:
                results.append(fut.result())
            except Exception as exc:
                # One engine dying shouldn't take down the fusion, but
                # log so operators can tell which engine is drifting.
                print(
                    f"[searxng] fanout engine {engine!r} failed: {type(exc).__name__}: {exc}",
                    file=sys.stderr,
                )
                continue
    return _rrf(results, limit=limit)


def search(query: str, *, limit: int = 10, **_: object) -> list[dict]:
    url = os.environ.get("SEARXNG_URL")
    if url:
        try:
            return _searxng_remote(query, limit=limit, url=url)
        except Exception as exc:
            # Don't swallow — operators who set SEARXNG_URL want to know
            # when their instance is down rather than silently being
            # downgraded to local fanout.
            print(
                f"[searxng] remote {url!r} failed, falling back to local fanout: "
                f"{type(exc).__name__}: {exc}",
                file=sys.stderr,
            )
    return _local_fanout(query, limit=limit)
