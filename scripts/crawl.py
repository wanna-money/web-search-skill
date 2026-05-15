"""Site crawler / mapper. Firecrawl `/crawl` and `/map` equivalent.

`map` mode = enumerate URLs only (cheap, no body fetched after the initial
parse). `crawl` mode = fetch each page and return clean markdown.

Defaults are deliberately conservative — bounded by `max_pages`, `max_depth`,
and respects `robots.txt` unless `--ignore-robots` is set. The crawler is
single-host by default (use `--no-same-host` to follow off-site links).

We use BFS so depth caps behave intuitively, and a small thread pool to
parallelize fetches without hammering a single host.
"""

from __future__ import annotations

import argparse
import collections
import concurrent.futures as cf
import json
import sys
import time
import urllib.parse
import urllib.robotparser

from selectolax.parser import HTMLParser

from scripts._http import DEFAULT_UA, get, text_of
from scripts._parsing import to_markdown

_SKIP_EXTENSIONS = {
    ".pdf", ".zip", ".tar", ".gz", ".bz2", ".7z", ".rar",
    ".mp3", ".mp4", ".m4a", ".wav", ".ogg", ".flac",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico",
    ".css", ".js", ".woff", ".woff2", ".ttf", ".eot",
    ".dmg", ".exe", ".pkg", ".apk",
}


def _same_host(a: str, b: str) -> bool:
    return urllib.parse.urlparse(a).netloc == urllib.parse.urlparse(b).netloc


def _robot_for(seed: str) -> urllib.robotparser.RobotFileParser | None:
    parsed = urllib.parse.urlparse(seed)
    if not parsed.scheme or not parsed.netloc:
        return None
    rp = urllib.robotparser.RobotFileParser()
    rp.set_url(f"{parsed.scheme}://{parsed.netloc}/robots.txt")
    try:
        rp.read()
    except Exception:
        return None
    return rp


def _discover_links(html: str, base: str) -> list[str]:
    tree = HTMLParser(html)
    out: list[str] = []
    seen: set[str] = set()
    for a in tree.css("a[href]"):
        href = (a.attributes.get("href") or "").strip()
        # Whitespace-only hrefs urljoin to the base itself, which creates a
        # self-referential loop when the crawler re-processes the seed.
        if not href or href.startswith(("javascript:", "mailto:", "tel:", "#")):
            continue
        absolute = urllib.parse.urljoin(base, href)
        absolute, _ = urllib.parse.urldefrag(absolute)
        if not absolute.startswith(("http://", "https://")):
            continue
        path = urllib.parse.urlparse(absolute).path.lower()
        if any(path.endswith(ext) for ext in _SKIP_EXTENSIONS):
            continue
        if absolute in seen:
            continue
        seen.add(absolute)
        out.append(absolute)
    return out


def _fetch_one(url: str) -> tuple[str, str, str, int] | None:
    """Returns (final_url, html, title, status) or None on failure."""
    try:
        resp = get(url)
    except Exception:
        return None
    if resp.status_code >= 400:
        return None
    ctype = resp.headers.get("content-type", "")
    # Skip only when the server explicitly declared a non-HTML type. An
    # absent / empty content-type is common on minimal servers and CDNs;
    # treating those as "probably HTML, try parsing" is far less surprising
    # than silently dropping them. The HTML parser will produce empty
    # output on truly binary content rather than crash.
    if ctype and "html" not in ctype.lower() and "xml" not in ctype.lower():
        return None
    html = text_of(resp)
    return str(resp.url), html, "", resp.status_code


def crawl(
    seed: str,
    *,
    mode: str = "crawl",
    max_pages: int = 50,
    max_depth: int = 3,
    same_host: bool = True,
    ignore_robots: bool = False,
    concurrency: int = 4,
    include_content: bool = True,
) -> dict:
    t0 = time.time()
    rp = None if ignore_robots else _robot_for(seed)

    visited: set[str] = set()
    queue: collections.deque[tuple[str, int]] = collections.deque([(seed, 0)])
    pages: list[dict] = []
    sitemap: list[str] = []

    while queue and len(pages) < max_pages:
        # Drain a batch up to `concurrency` at the same BFS depth slice.
        batch: list[tuple[str, int]] = []
        while queue and len(batch) < concurrency:
            url, depth = queue.popleft()
            if url in visited:
                continue
            # rp.can_fetch can raise on a malformed robots.txt that the
            # stdlib parser accepted at read() but trips over later (rare,
            # but observed on sites with non-UTF8 robots.txt or nested
            # control chars in User-agent lines). One bad rule shouldn't
            # kill the whole crawl — treat parser errors as "allow" and
            # log so operators can investigate.
            if rp is not None:
                try:
                    if not rp.can_fetch(DEFAULT_UA, url):
                        continue
                except Exception as exc:
                    print(
                        f"[crawl] robots.txt can_fetch raised for {url!r}: "
                        f"{type(exc).__name__}: {exc} — allowing",
                        file=sys.stderr,
                    )
            if same_host and not _same_host(seed, url):
                continue
            visited.add(url)
            batch.append((url, depth))

        if not batch:
            continue

        with cf.ThreadPoolExecutor(max_workers=len(batch)) as pool:
            futures = {pool.submit(_fetch_one, url): (url, depth) for url, depth in batch}
            for fut in cf.as_completed(futures):
                url, depth = futures[fut]
                result = fut.result()
                if not result:
                    continue
                # Hard cap inside the batch loop too — without this, a batch
                # of `concurrency` fetches can overshoot max_pages by up to
                # `concurrency - 1` pages (the outer `while` only re-checks
                # between batches).
                if len(pages) >= max_pages:
                    break
                final_url, html, _title, status = result
                sitemap.append(final_url)
                if mode == "crawl":
                    # to_markdown does a lot of DOM work and can blow up on
                    # pathological markup. One bad page shouldn't kill the
                    # whole crawl — skip it and keep going.
                    try:
                        md, meta = to_markdown(html, base_url=final_url)
                    except Exception as exc:
                        print(
                            f"[crawl] to_markdown failed for {final_url!r}: "
                            f"{type(exc).__name__}: {exc}",
                            file=sys.stderr,
                        )
                        md, meta = "", {}
                    page = {"url": final_url, "depth": depth, "title": meta.get("title", ""), "status": status}
                    if include_content:
                        page["markdown"] = md
                    pages.append(page)
                else:
                    pages.append({"url": final_url, "depth": depth, "status": status})

                if depth < max_depth and len(pages) + len(queue) < max_pages * 4:
                    for link in _discover_links(html, final_url):
                        if link not in visited:
                            queue.append((link, depth + 1))

    return {
        "seed": seed,
        "mode": mode,
        "pages": pages,
        "sitemap": sorted(set(sitemap)),
        "took_ms": int((time.time() - t0) * 1000),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="crawl",
        description="BFS crawler / sitemap. Bounded by max-pages and max-depth, respects robots.txt.",
    )
    parser.add_argument("seed")
    parser.add_argument("--mode", choices=["crawl", "map"], default="crawl",
                        help="crawl: fetch and parse each page; map: enumerate URLs only")
    parser.add_argument("--max-pages", type=int, default=50)
    parser.add_argument("--max-depth", type=int, default=3)
    parser.add_argument("--same-host", dest="same_host", action="store_true", default=True)
    parser.add_argument("--no-same-host", dest="same_host", action="store_false")
    parser.add_argument("--ignore-robots", action="store_true")
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--no-content", dest="include_content", action="store_false", default=True,
                        help="omit `markdown` from each page (keeps response small)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    result = crawl(
        args.seed,
        mode=args.mode,
        max_pages=args.max_pages,
        max_depth=args.max_depth,
        same_host=args.same_host,
        ignore_robots=args.ignore_robots,
        concurrency=args.concurrency,
        include_content=args.include_content,
    )
    if args.json:
        json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
        return 0
    print(f"seed={result['seed']}  mode={result['mode']}  "
          f"pages={len(result['pages'])}  took={result['took_ms']}ms")
    for p in result["pages"]:
        title = p.get("title", "")
        print(f"  [{p['depth']}] {p['url']}{('  — ' + title) if title else ''}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
