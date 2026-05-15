"""Brave Search HTML scraper. Brave shows clean snippets and is less
aggressive about UA fingerprinting than Bing, which makes it a good fallback.
"""

from __future__ import annotations

from selectolax.parser import HTMLParser

from scripts._http import get, text_of
from scripts._parsing import normalize_url, squish

URL = "https://search.brave.com/search"
RESULT_SEL = "div.snippet[data-type='web'], div.snippet"
TITLE_SEL = "a.heading-serpresult, a.h, a"
SNIPPET_SEL = "div.snippet-description, p.snippet-description"


def search(query: str, *, limit: int = 10, **_: object) -> list[dict]:
    resp = get(URL, params={"q": query, "source": "web"})
    resp.raise_for_status()
    tree = HTMLParser(text_of(resp))
    out: list[dict] = []
    seen: set[str] = set()
    # RESULT_SEL is a union ("...[data-type='web'], div.snippet") — selectolax
    # emits duplicate nodes when the same element matches both branches, so
    # we dedup by final href.
    for node in tree.css(RESULT_SEL):
        a = node.css_first(TITLE_SEL)
        if a is None:
            continue
        href = normalize_url(a.attributes.get("href", "") or "")
        if not href.startswith("http") or "brave.com" in href:
            continue
        if href in seen:
            continue
        seen.add(href)
        title_el = node.css_first(".title, .url, a")
        title = squish(title_el.text()) if title_el else squish(a.text())
        snippet_el = node.css_first(SNIPPET_SEL)
        out.append(
            {
                "title": title,
                "url": href,
                "snippet": squish(snippet_el.text()) if snippet_el else "",
                "score": None,
                "published": None,
            }
        )
        if len(out) >= limit:
            break
    return out
