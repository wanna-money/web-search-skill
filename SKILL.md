---
name: web-search
description: Self-hosted web-search toolkit for AI agents (Hermes, OpenClaw, and any framework that needs live web access). Replicates the core capabilities of Tavily / Exa / Parallel / Firecrawl — `search`, `fetch`/`extract`, `answer`, and `crawl`/`map` — without relying on any paid third-party search API. All scripts are Python, use free sources (DuckDuckGo HTML, Bing HTML, Brave HTML, Baidu, Sogou, plus a SearXNG-style multi-engine aggregator), and are callable from the shell or importable as a library. Use this skill whenever the user wants to give an agent web access, build a research tool, compare Tavily/Exa/Firecrawl, scrape+clean web pages, or needs an offline replacement for a commercial search API.
license: MIT
---

# web-search

Self-hosted replacement for Tavily / Exa / Parallel / Firecrawl. Four capabilities, one surface:

| Capability | What it does | Equivalent in paid APIs |
|---|---|---|
| `search`  | Query an engine (or a fleet of engines), return `{title,url,snippet,score}` list | Tavily `/search`, Exa `/search`, Parallel web search, Firecrawl `/search` |
| `extract` | Fetch a URL, strip nav/ads/boilerplate, return clean Markdown + metadata | Firecrawl `/scrape`, Exa `/contents`, Tavily `/extract` |
| `answer`  | search → extract top-k → synthesize a grounded answer with citations | Tavily `answer=true`, Exa `/answer` |
| `crawl`   | BFS from a seed URL within the same host, respect robots.txt, return a site map + optional content | Firecrawl `/crawl` + `/map` |

No API keys required for the default backends. Everything is scraped from public endpoints or uses an engine's own free HTML interface.

## When to reach for what

- User wants **one-shot research** → `answer`
- User wants **a list of candidate URLs** → `search`
- User wants **the clean text of a known page** → `extract`
- User wants **everything under `docs.foo.com/`** → `crawl`

Small models tend to over-fetch. Prefer `search --limit 5` over `--limit 50`, and prefer `extract` on the 2-3 best URLs over crawling an entire site.

## Quick start

All scripts live in `scripts/` and share a single CLI style: `python -m scripts.<tool> <args> --json`.

```bash
# 1. Install deps (one-time)
pip install -r scripts/requirements.txt

# 2. Search
python -m scripts.search "claude code plugins" --engine auto --limit 5 --json

# 3. Extract a page to Markdown
python -m scripts.extract https://docs.anthropic.com/claude-code --json

# 4. End-to-end answer with citations
python -m scripts.answer "what is the context window of claude sonnet 4.6" --top-k 3

# 5. Crawl a docs site (capped)
python -m scripts.crawl https://docs.example.com --max-pages 50 --same-host --json
```

Run from the skill root (`cd` into it first) so `python -m scripts.<tool>` resolves the package.

## Engines and routing

`--engine auto` picks the right backend based on query language and availability. Override with `--engine <name>` when you need deterministic behavior.

| Engine | Key? | Region | Notes |
|---|---|---|---|
| `duckduckgo` | no | global (en) | Default for non-Chinese queries. HTML endpoint, no rate-limit surprises. |
| `bing`       | no | global | HTML scrape. Good fallback when DDG is blocked. |
| `brave`      | no | global | HTML scrape, cleaner snippets. |
| `baidu`      | no | CN | Default for Chinese queries. |
| `sogou`      | no | CN | Alternative CN engine, good for Weixin/知乎 content. |
| `searxng`    | no | configurable | Multi-engine aggregator — hits 3+ engines in parallel and merges by reciprocal-rank-fusion. Most robust but slowest. |
| `bing_api`   | **yes** | global | Uses `BING_SEARCH_V7_KEY` if set. Optional — only if user opts in. |

All engines return the same schema, so downstream code doesn't change when you swap.

## Environment variables

API keys are **only** read from the environment — never persisted, never passed as CLI flags. Missing keys silently disable that engine (they're all optional).

| Var | Used by | Required? |
|---|---|---|
| `BING_SEARCH_V7_KEY` | `bing_api` engine | No |
| `SEARXNG_URL`        | `searxng` engine  | No (defaults to a public instance list; prefer self-hosted) |
| `WEB_SEARCH_USER_AGENT` | all engines | No (defaults to a realistic Chrome UA) |
| `WEB_SEARCH_TIMEOUT` | all | No (default 15s) |
| `WEB_SEARCH_PROXY` | all | No (e.g. `http://127.0.0.1:7890`) |

## Output schema

Every script emits the same JSON shape so tools can pipe into each other.

```json
{
  "query": "...",
  "engine": "duckduckgo",
  "results": [
    {"title": "...", "url": "https://...", "snippet": "...", "score": 0.87, "published": null}
  ],
  "took_ms": 812
}
```

`extract`, `answer`, and `crawl` add fields (`markdown`, `answer`, `citations`, `sitemap`) but never remove the ones above.

## Integrating into an agent framework

Two common shapes:

**Shape A — expose scripts as OpenAI-style tools** (Hermes, OpenClaw, function calling):
- One tool per capability (`search`, `extract`, `answer`, `crawl`).
- Hand the agent the JSON schema in `references/api-reference.md`.
- Route the call to `subprocess.run(["python", "-m", "scripts.<tool>", ...])` or import the function directly.

**Shape B — import the Python functions directly:**
```python
from scripts.search import search
from scripts.extract import extract
hits = search("langgraph vs autogen", limit=5)
doc = extract(hits[0]["url"])
```

See `references/integration.md` for worked examples with Hermes and OpenClaw.

## Files in this skill

```
web-search/
├── SKILL.md                      # this file
├── scripts/
│   ├── requirements.txt          # httpx, selectolax, readability-lxml, markdownify, ...
│   ├── search.py                 # multi-engine search dispatcher
│   ├── extract.py                # URL → clean Markdown
│   ├── answer.py                 # search + extract + synthesize
│   ├── crawl.py                  # same-host BFS with robots.txt
│   ├── _http.py                  # shared httpx client, retry, UA, proxy
│   ├── _parsing.py               # shared HTML → text utilities
│   └── engines/
│       ├── duckduckgo.py
│       ├── bing.py
│       ├── brave.py
│       ├── baidu.py
│       ├── sogou.py
│       ├── searxng.py
│       └── bing_api.py
├── references/
│   ├── api-reference.md          # JSON schemas + CLI flags for every tool
│   ├── providers.md              # how each engine is scraped, what breaks, how to fix
│   └── integration.md            # agent-framework adapters (Hermes, OpenClaw, OpenAI tools)
└── assets/
    └── tool-schemas.json         # ready-to-paste OpenAI/Anthropic tool schemas
```

When you (the agent reading this skill) need to modify a backend, start in `references/providers.md` — it documents the exact DOM selectors each engine relies on, which is the thing most likely to drift.

## Failure modes to know about

- **HTML engines drift.** Baidu/Bing/DDG change class names every few months. Symptom: 0 results for everything. Fix: open `engines/<name>.py` and update the CSS selectors — the parser layer is 20-30 lines per engine and meant to be edited.
- **Rate limits from scraping.** Too many queries in a minute → 429 or soft-block. The shared `_http.py` implements exponential backoff + rotation across engines; if you still hit it, set `WEB_SEARCH_PROXY`.
- **Readability failures on JS-heavy pages.** `extract` uses static fetch + readability-lxml, which misses SPA content. For those URLs, `extract --render` falls back to `playwright` (optional, lazily imported; prompts to install if missing).
- **Non-UTF-8 encodings.** Baidu/Sogou pages sometimes return GBK. `_http.py` sniffs encoding from `<meta>` + `chardet`; if output looks mojibake, pass `--encoding gbk`.

## What this skill does NOT do

- **No proprietary-API call-through.** If the user wants the *actual* Tavily/Exa/Firecrawl API, use their SDK directly — this skill is the open-source alternative.
- **No model calls by default.** `answer` synthesizes extractively (sentence selection + dedup). Plug in an LLM by overriding `answer.synthesize()` — see the docstring.
- **No account/session-gated content.** Scrapers operate as anonymous clients. Anything behind a login needs its own auth path.
