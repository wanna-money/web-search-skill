"""URL → clean Markdown extractor. Firecrawl `/scrape` / Exa `/contents` equivalent.

Uses a static fetch by default. JS-rendered pages (`--render`) fall through
to Playwright if it's installed — we import lazily so the dependency remains
optional.
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from scripts._http import get, text_of
from scripts._parsing import to_markdown


def extract(url: str, *, render: bool = False) -> dict:
    t0 = time.time()
    if render:
        html, final_url, status = _render(url)
    else:
        resp = get(url)
        html = text_of(resp)
        final_url = str(resp.url)
        status = resp.status_code

    markdown, meta = to_markdown(html, base_url=final_url)
    took_ms = int((time.time() - t0) * 1000)
    return {
        "url": url,
        "final_url": final_url,
        "status": status,
        "title": meta.get("title", ""),
        "markdown": markdown,
        "metadata": {k: v for k, v in meta.items() if k != "title"},
        "took_ms": took_ms,
    }


def _render(url: str) -> tuple[str, str, int]:
    try:
        from playwright.sync_api import sync_playwright  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "--render requires playwright. Install with: "
            "pip install playwright && playwright install chromium"
        ) from exc

    with sync_playwright() as pw:
        # `sync_playwright()` closes the driver, but NOT any browsers we
        # launched — those must be closed by us explicitly. The try/finally
        # starts at the launch so a crash in `new_page()` or later still
        # frees the browser process (previously the finally only covered
        # steps *after* new_page, so a new_page failure leaked the browser).
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            # `domcontentloaded` is more reliable than `networkidle` — many
            # SPAs poll/heartbeat indefinitely so networkidle never fires.
            resp = page.goto(url, wait_until="domcontentloaded")
            if resp is None:
                # goto returned None means navigation failed before any
                # response (DNS error, refused connection, blocked by CSP).
                # Faking status=200 here would silently produce an
                # about:blank "successful" extraction — fail loudly instead.
                raise RuntimeError(f"playwright: goto returned no response for {url}")
            html = page.content()
            status = resp.status
            final = page.url
            return html, final, status
        finally:
            browser.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="extract",
        description="Fetch a URL and return clean Markdown + metadata.",
    )
    parser.add_argument("url")
    parser.add_argument("--render", action="store_true", help="use Playwright for JS-heavy pages")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    result = extract(args.url, render=args.render)
    if args.json:
        json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
        return 0
    print(f"# {result['title']}\n")
    print(f"<{result['final_url']}>  ({result['status']}, {result['took_ms']}ms)\n")
    print(result["markdown"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
