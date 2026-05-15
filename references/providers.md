# Provider Notes

This is the operational reference for each search engine backend. When a backend breaks — usually due to DOM drift or a new anti-bot layer — this is where you come to triage and fix.

All engines live in `scripts/engines/<name>.py` and conform to one function:

```python
def search(query: str, *, limit: int = 10, **_: object) -> list[dict]: ...
```

Each result is `{"title", "url", "snippet", "score", "published"}`. `score` and `published` may be `None`.

---

## The pattern every HTML engine follows

```python
URL = "https://<engine>/search"   # endpoint — change here first if blocked
RESULT_SELECTOR = "..."           # the outer element wrapping each result
TITLE_SELECTOR  = "..."           # the clickable heading anchor
LINK_SELECTOR   = "..."           # the href source (usually same as title)
SNIPPET_SELECTOR = "..."          # the preview text
```

Every engine file is 20-40 lines. When selectors drift, you change these constants and ship.

The URL-normalization step (unwrapping redirect wrappers like `duckduckgo.com/l/?uddg=...`) lives in `_parsing.py:normalize_url`. If an engine returns opaque redirect URLs, that's where to patch.

---

## `duckduckgo`

**Endpoint:** `https://html.duckduckgo.com/html/` (POST-like behavior via GET `?q=<query>`)

**Selectors:**
- `div.result` — each result card
- `a.result__a` — title + link
- `a.result__snippet, div.result__snippet` — snippet

**Quirks:**
- URLs come wrapped as `//duckduckgo.com/l/?uddg=<encoded>&rut=...`. We unwrap in `normalize_url`.
- The HTML endpoint is explicitly unofficial but stable (as of 2025 it's been the recommendation in every scraping tutorial for years).
- Occasional CAPTCHA challenges from residential IPs — set `WEB_SEARCH_PROXY` to route through a datacenter IP or rotate UAs.

**When it breaks:** symptom is zero results. First try the plain `https://duckduckgo.com/?q=...` endpoint (with `format=json` it sometimes returns partial data for instant answers but not web results). If DDG has rotated class names, open Chrome, search, copy the outer HTML, and update `RESULT_SELECTOR` / `result__a`.

---

## `bing`

**Endpoint:** `https://www.bing.com/search?q=<query>`

**Selectors:**
- `li.b_algo` — result card
- `h2 a` — title + link
- `div.b_caption p, p.b_lineclamp*` — snippet (Bing uses `b_lineclamp1`, `b_lineclamp2`, ... depending on snippet length)

**Quirks:**
- Bing sometimes redirects URLs through `bing.com/ck/a?...&u=a1<base64>`. `_parsing.normalize_url` decodes the `u=a1<...>` prefix.
- Market-aware: add `&mkt=en-US` or `&mkt=zh-CN` if you need region-specific results.

**When it breaks:** Bing aggressively A/B tests its layout. Inspect the page, find the wrapper `<li>`, and update `li.b_algo` → whatever they renamed it to (historically it's been `b_algo` for a decade, but nothing says forever).

---

## `brave`

**Endpoint:** `https://search.brave.com/search?q=<query>&source=web`

**Selectors:**
- `div.snippet[data-type='web']` — result card
- `a.heading-serpresult, a.result-header` — title
- `.snippet-description, .snippet-content` — snippet

**Quirks:**
- Cleaner HTML than Bing/DDG, generally easier to parse.
- Rate limits kick in around ~30 queries/minute per IP. Rotate UAs and use a proxy for higher volume.

---

## `baidu`

**Endpoint:** `https://www.baidu.com/s?wd=<query>&rn=<limit>`

**Selectors:**
- `div.result, div.result-op, div.c-container` — Baidu uses multiple classes depending on the result type (organic, op/富媒体, sitelinks)
- `h3 a, a.t` — title
- `.c-abstract, [class*="abstract"]` — snippet

**Quirks:**
- URLs point at `www.baidu.com/link?url=<opaque>` — these are redirect URLs that resolve to the real target server-side. `normalize_url` keeps them as-is (resolving them means one extra GET per result). Downstream `extract()` follows the redirect transparently.
- Baidu returns GBK-encoded pages on some edges. `_http.text_of` uses `charset-normalizer` to recover.
- Has multiple anti-bot layers. Set `WEB_SEARCH_PROXY` to a CN-exit proxy for reliable access from outside China.

**When it breaks:** Baidu layouts the most chaotic. The fix is almost always broadening the `RESULT_SELECTOR` — add another class to the comma-separated list.

---

## `sogou`

**Endpoint:** `https://www.sogou.com/web?query=<query>`

**Selectors:**
- `.vrwrap, .result` — result card
- `h3.vr-title a, h3 a` — title
- `.str_info, .str-text-info, .fz-mid` — snippet

**Quirks:**
- Good for Weixin 公众号 and 知乎 content that Baidu sometimes suppresses.
- Relative hrefs — we prefix with `https://www.sogou.com` in the engine file.
- Like Baidu, sensitive to non-CN IPs; use a proxy if you see blank result pages.

---

## `searxng` — aggregator with two modes

### Mode 1: remote SearXNG instance (preferred)

If `SEARXNG_URL` is set, we call that instance's `/search?format=json` endpoint. SearXNG already solves rate-limiting, UA rotation, and parsing across 70+ engines — let it do its job.

Self-host with `docker run -p 8080:8080 searxng/searxng` and set `SEARXNG_URL=http://localhost:8080`.

### Mode 2: local fan-out + RRF

No env var? We fan out to 3 of our own engines in parallel (duckduckgo+bing+brave for Latin-script queries, baidu+sogou+bing for Chinese) and merge by reciprocal-rank-fusion:

```
score(url) = Σ_over_engines 1 / (k + rank_i(url))    where k=60
```

Dedup by URL, keep the longest snippet across engines. This is the same formula Elasticsearch's `rrf` retriever uses — no calibration needed, each engine just contributes a rank.

**When it breaks:** one engine failing silently won't break the aggregator — we swallow per-engine exceptions. To debug, call each underlying engine directly with `--engine <name>`.

---

## `bing_api` — official Azure Bing v7 (optional)

The only engine that talks to a paid API. Kept because some users already have a key from Azure and prefer Bing's quality. Read `BING_SEARCH_V7_KEY` from env; raises `MissingKeyError` if absent.

**Docs:** https://learn.microsoft.com/en-us/bing/search-apis/bing-web-search

Note: Microsoft announced retirement of the Bing Search APIs (effective August 2025). This engine may stop working — treat it as legacy. Prefer the HTML-scraping engines for longevity.

---

## Adding a new engine

1. Create `scripts/engines/<name>.py` exposing `search(query, *, limit, **_)`.
2. Follow the pattern: constants at top, single function, return the normalized dict.
3. Register it in `scripts/search.py` → `ENGINES`.
4. Optionally add it to the fallback chain in `search.search()`.
5. Add it to the `_local_fanout` lists in `engines/searxng.py` if it's a general-purpose engine.

Smoke test:
```bash
python -m scripts.search "hello world" --engine <name> --limit 3
```

---

## Anti-bot countermeasures

Rate limits are the #1 operational issue. The skill ships with:

- **UA rotation** (`_http.UA_POOL` — 3 realistic Chrome UAs).
- **Exponential backoff** on 429/503 (1.5s → 3s → 6s with jitter).
- **Optional proxy** via `WEB_SEARCH_PROXY`.
- **Automatic fallback** across engines.

If you're running at scale (>100 queries/minute), layer on:

- A residential proxy pool (Bright Data, Oxylabs) — set `WEB_SEARCH_PROXY` per-request by swapping env vars.
- A local SearXNG instance with its own proxy config.
- Request-level caching (none built in — add your own LRU on top of `search()`).
