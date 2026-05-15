"""Sogou (搜狗) HTML scraper. Complements Baidu by surfacing Weixin公众号
and 知乎 content more reliably.

Sogou intercepts outbound clicks with a /link?url=... page that 302s to the
real target; like Baidu we keep the wrapper URL and let the caller follow
the redirect themselves (the extract step already follows redirects).
"""

from __future__ import annotations

from selectolax.parser import HTMLParser

from scripts._http import get, text_of
from scripts._parsing import squish

URL = "https://www.sogou.com/web"
RESULT_SEL = "div.results div.vrwrap, div.results div.rb, div.vrwrap"
TITLE_SEL = "h3.vr-title a, h3 a, a"
SNIPPET_SEL = "div.str-text-info, div.fz-mid, p.star-wiki"


def search(query: str, *, limit: int = 10, **_: object) -> list[dict]:
    resp = get(URL, params={"query": query, "num": max(limit, 10)})
    resp.raise_for_status()
    tree = HTMLParser(text_of(resp))
    out: list[dict] = []
    seen: set[str] = set()
    # RESULT_SEL is a union — `div.vrwrap` lives both bare and inside
    # `div.results`, so selectolax can yield the same node twice. Dedup
    # by final href.
    for node in tree.css(RESULT_SEL):
        a = node.css_first(TITLE_SEL)
        if a is None:
            continue
        href = a.attributes.get("href", "") or ""
        if href.startswith("/"):
            href = "https://www.sogou.com" + href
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
