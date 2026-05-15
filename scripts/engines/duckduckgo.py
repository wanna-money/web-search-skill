"""DuckDuckGo HTML endpoint scraper.

Uses html.duckduckgo.com which intentionally serves a no-JS, scrape-friendly
result page. Selectors here match the May 2026 layout — bump the
`SELECTORS` constants if results dry up.
"""

from __future__ import annotations

from selectolax.parser import HTMLParser

from scripts._http import get, text_of
from scripts._parsing import normalize_url, squish

URL = "https://html.duckduckgo.com/html/"
RESULT_SEL = "div.result"
TITLE_SEL = "a.result__a"
SNIPPET_SEL = "a.result__snippet, div.result__snippet"


def search(query: str, *, limit: int = 10, **_: object) -> list[dict]:
    resp = get(URL, params={"q": query, "kl": "us-en"})
    resp.raise_for_status()
    tree = HTMLParser(text_of(resp))
    out: list[dict] = []
    for node in tree.css(RESULT_SEL):
        a = node.css_first(TITLE_SEL)
        if a is None:
            continue
        href = normalize_url(a.attributes.get("href", "") or "")
        if not href.startswith("http"):
            continue
        # DuckDuckGo routes paid ads through /y.js — skip them.
        if "duckduckgo.com/y.js" in href:
            continue
        snippet_el = node.css_first(SNIPPET_SEL)
        out.append(
            {
                "title": squish(a.text()),
                "url": href,
                "snippet": squish(snippet_el.text()) if snippet_el else "",
                "score": None,
                "published": None,
            }
        )
        if len(out) >= limit:
            break
    return out
