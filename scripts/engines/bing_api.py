"""Bing Web Search v7 API client (optional, opt-in).

This is the only engine in the skill that talks to a paid API. It's kept
because some users already have a key from Azure and prefer Bing's result
quality over scraped HTML. Disabled automatically when the key is absent.

Docs: https://learn.microsoft.com/en-us/bing/search-apis/bing-web-search
"""

from __future__ import annotations

import os

from scripts._http import get


class MissingKeyError(RuntimeError):
    pass


def search(query: str, *, limit: int = 10, **_: object) -> list[dict]:
    key = os.environ.get("BING_SEARCH_V7_KEY")
    if not key:
        raise MissingKeyError(
            "bing_api engine requires BING_SEARCH_V7_KEY to be set. "
            "Unset it or pick a different engine."
        )
    resp = get(
        "https://api.bing.microsoft.com/v7.0/search",
        params={"q": query, "count": min(max(limit, 1), 50), "responseFilter": "Webpages"},
        headers={"Ocp-Apim-Subscription-Key": key},
        # Bing v7 returns 429 when the *monthly quota* is exhausted, not
        # just on transient throttling. Auto-retrying burns the little
        # quota that remains and delays the error the user needs to see.
        retries=0,
    )
    resp.raise_for_status()
    data = resp.json()
    # Defensive None-coercion at every level. Bing v7 occasionally returns
    # `{"webPages": null}` (no results) or `{"webPages": {"value": null}}`
    # (transient backend hiccup). `.get("value", [])` only defaults when
    # the *key* is missing — explicit None slips through and crashes the
    # `[:limit]` slice below. The outer `or {}` already handles the first
    # level; the inner `or []` handles the second.
    items = (data.get("webPages") or {}).get("value") or []
    out: list[dict] = []
    for item in items[:limit]:
        out.append(
            {
                "title": item.get("name") or "",
                "url": item.get("url") or "",
                "snippet": item.get("snippet") or "",
                "score": None,
                "published": item.get("dateLastCrawled"),
            }
        )
    return out
