"""HTML parsing helpers shared by extract.py and the engine modules.

Two layers:
- selectolax for fast CSS-selector queries inside engine result-page parsers.
- readability-lxml + markdownify for full-page article extraction.
"""

from __future__ import annotations

import re
from typing import Iterable
from urllib.parse import parse_qs, unquote, urljoin, urlparse

from selectolax.parser import HTMLParser, Node


def first_text(node: Node | None, selector: str) -> str:
    if node is None:
        return ""
    el = node.css_first(selector)
    return el.text(strip=True) if el is not None else ""


def first_attr(node: Node | None, selector: str, attr: str) -> str:
    if node is None:
        return ""
    el = node.css_first(selector)
    if el is None:
        return ""
    return el.attributes.get(attr, "") or ""


def iter_results(html: str, selector: str) -> Iterable[Node]:
    tree = HTMLParser(html)
    yield from tree.css(selector)


def normalize_url(href: str, base: str | None = None) -> str:
    """Some engines wrap outbound links in a redirect. Unwrap the common ones
    so downstream tools see the real destination."""
    if not href:
        return ""
    if base:
        href = urljoin(base, href)

    # DuckDuckGo /l/?uddg=https%3A//...
    if "duckduckgo.com/l/" in href:
        q = parse_qs(urlparse(href).query)
        if "uddg" in q:
            return unquote(q["uddg"][0])
    # Bing /ck/a?...&u=https%3A//... (base64'd, sometimes prefixed with "a1")
    if "bing.com/ck/a" in href:
        q = parse_qs(urlparse(href).query)
        if "u" in q:
            decoded = unquote(q["u"][0])
            if decoded.startswith("a1"):
                decoded = decoded[2:]
            try:
                import base64

                # base64 padding must make length % 4 == 0. Blindly
                # appending "==" breaks inputs that are already aligned
                # (raises binascii.Error), which we'd then swallow and
                # return the wrapper — hiding a real resolution.
                pad = "=" * (-len(decoded) % 4)
                return base64.b64decode(decoded + pad).decode("utf-8", errors="ignore") or href
            except Exception:
                return href
    # Baidu /link?url=...  — the `url=` value is a short-code (≈10 chars),
    # NOT the real destination; Baidu resolves it via a 302. Returning the
    # short-code alone would strand it (dedup breaks; the string isn't
    # usable as a URL). Keep the wrapper so follow_redirects can pull
    # the real target at fetch time.
    if "baidu.com/link" in href:
        return href
    return href


_WS_RE = re.compile(r"\s+")


def squish(text: str) -> str:
    return _WS_RE.sub(" ", text).strip()


def to_markdown(html: str, base_url: str | None = None) -> tuple[str, dict]:
    """HTML → (markdown, metadata) using readability for boilerplate stripping."""
    from readability import Document  # type: ignore
    from markdownify import markdownify as md  # type: ignore

    doc = Document(html)
    title = doc.short_title() or ""
    summary_html = doc.summary(html_partial=True)
    markdown = md(summary_html, heading_style="ATX", strip=["script", "style"])
    markdown = re.sub(r"\n{3,}", "\n\n", markdown).strip()

    meta: dict = {"title": title}
    tree = HTMLParser(html)
    desc = tree.css_first('meta[name="description"]')
    if desc is not None:
        # selectolax's `attributes.get("content", "")` returns None (not "")
        # when the attribute is present but valueless, e.g.
        # `<meta name=description content>` — the default only applies when
        # the *key* is missing. Coerce to str so downstream consumers don't
        # inherit a surprise None that violates the metadata schema.
        meta["description"] = desc.attributes.get("content") or ""
    og_title = tree.css_first('meta[property="og:title"]')
    if og_title is not None and not title:
        meta["title"] = og_title.attributes.get("content") or ""
    canonical = tree.css_first('link[rel="canonical"]')
    if canonical is not None:
        href = canonical.attributes.get("href") or ""
        if href and base_url:
            meta["canonical"] = urljoin(base_url, href)
        elif href:
            meta["canonical"] = href

    return markdown, meta


def is_chinese(text: str) -> bool:
    """Cheap heuristic for engine routing — true iff a sizable chunk of the
    query is CJK characters. Uses a single contiguous sweep
    U+3400..U+9FFF (CJK Ext-A + the Yijing Hexagrams gap + Unified
    Ideographs) plus the Compatibility block U+F900..U+FAFF. The gap
    (Yijing Hexagrams U+4DC0..U+4DFF) is only used in Chinese divination
    text, so folding it into the CJK range is the right call for
    *routing*. Ext-B+ (U+20000+) is rare enough in queries to skip."""
    if not text:
        return False
    cjk = sum(
        1
        for ch in text
        if ("㐀" <= ch <= "鿿") or ("豈" <= ch <= "﫿")
    )
    return cjk >= max(2, len(text) // 4)
