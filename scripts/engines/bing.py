"""Bing HTML scraper. The desktop Bing layout is volatile; we deliberately
target conservative selectors that have been stable for years (`li.b_algo`).
"""

from __future__ import annotations

from selectolax.parser import HTMLParser

from scripts._http import get, text_of
from scripts._parsing import normalize_url, squish

URL = "https://www.bing.com/search"
RESULT_SEL = "li.b_algo"
TITLE_SEL = "h2 a"
SNIPPET_SEL = "div.b_caption p, p.b_lineclamp4, p.b_lineclamp3, p.b_lineclamp2"


def search(query: str, *, limit: int = 10, **_: object) -> list[dict]:
    # Bing caps `count` at 50; higher values are usually silently clamped
    # but occasionally trigger an error page, so clamp explicitly.
    count = min(max(limit, 10), 50)
    resp = get(URL, params={"q": query, "form": "QBLH", "count": count})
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
