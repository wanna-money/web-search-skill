"""Baidu (百度) HTML scraper. Default engine for Chinese queries.

Baidu wraps outbound URLs in /link?url=... redirects that are *also* a 302
to the real site — so we don't try to resolve them here (that would multiply
request count). `normalize_url` already pulls the target URL out of the
query string.
"""

from __future__ import annotations

from selectolax.parser import HTMLParser

from scripts._http import get, text_of
from scripts._parsing import normalize_url, squish

URL = "https://www.baidu.com/s"
RESULT_SEL = "div.result, div.result-op, div.c-container"
TITLE_SEL = "h3 a, a.t"
SNIPPET_SEL = "div.c-abstract, span.content-right_8Zs40, div[class*='abstract']"


def search(query: str, *, limit: int = 10, **_: object) -> list[dict]:
    resp = get(URL, params={"wd": query, "rn": max(limit, 10)})
    resp.raise_for_status()
    tree = HTMLParser(text_of(resp))
    out: list[dict] = []
    seen: set[str] = set()
    # RESULT_SEL is a union ("div.result, div.result-op, div.c-container"),
    # and Baidu pages frequently mark a single block with both `result` and
    # `c-container` classes — selectolax then yields the same node from each
    # branch. Dedup by final href to avoid duplicate hits.
    for node in tree.css(RESULT_SEL):
        a = node.css_first(TITLE_SEL)
        if a is None:
            continue
        # Baidu marks paid ads with a child span carrying data-tuiguang — skip them.
        if node.css_first("[data-tuiguang]") is not None:
            continue
        href = normalize_url(a.attributes.get("href", "") or "")
        if not href.startswith("http"):
            continue
        if href in seen:
            continue
        seen.add(href)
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
