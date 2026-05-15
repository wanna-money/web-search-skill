# API Reference

Every script has both a **CLI** and an importable **Python function**. This file documents both. For a high-level mental model, start at `SKILL.md`. For how the engines work under the hood, see `providers.md`.

All CLI tools share `--json` (machine-readable output) — use it from agents. Without `--json`, you get a human-readable table intended for terminals.

---

## `search` — multi-engine dispatcher

**CLI**
```bash
python -m scripts.search "<query>" [--engine auto|duckduckgo|bing|brave|baidu|sogou|searxng|bing_api] [--limit 10] [--json]
```

**Python**
```python
from scripts.search import search
results = search(query, engine="auto", limit=10)
```

**Input**

| Field | Type | Default | Notes |
|---|---|---|---|
| `query` | str | — | Free-form search query. |
| `engine` | str | `"auto"` | `auto` = Baidu for Chinese queries, DuckDuckGo otherwise. |
| `limit` | int | `10` | Max results. Engines that over-return are truncated. |

**Output** (JSON, `--json`)
```json
{
  "query": "claude code plugins",
  "engine": "duckduckgo",
  "results": [
    {
      "title": "Claude Code plugins",
      "url": "https://docs.anthropic.com/claude-code/plugins",
      "snippet": "Plugins extend Claude Code with ...",
      "score": null,
      "published": null
    }
  ],
  "took_ms": 812
}
```

`score` is only populated by `searxng` (RRF) and paid APIs. `published` is only populated by engines that expose it (bing_api does; HTML-scraped engines don't).

**Fallback behavior**
`search()` tries the chosen engine first. If it returns zero results (soft block, layout drift, etc.), it falls back through `[bing, brave, duckduckgo]` for English or `[sogou, bing]` for Chinese. To disable fallbacks, pick one engine and catch empty results yourself.

---

## `extract` — URL → clean Markdown

**CLI**
```bash
python -m scripts.extract <url> [--render] [--json]
```

**Python**
```python
from scripts.extract import extract
doc = extract(url, render=False)
```

**Input**

| Field | Type | Default | Notes |
|---|---|---|---|
| `url` | str | — | Absolute URL. |
| `render` | bool | `False` | `True` → route through Playwright for JS-rendered pages. Requires `pip install playwright && playwright install chromium`. |

**Output**
```json
{
  "url": "https://docs.anthropic.com/claude-code",
  "final_url": "https://docs.anthropic.com/en/docs/claude-code/overview",
  "status": 200,
  "title": "Claude Code — Overview",
  "markdown": "# Claude Code\n\n...",
  "metadata": {
    "description": "Agentic coding tool ...",
    "og:image": "https://...",
    "canonical": "https://..."
  },
  "took_ms": 1340
}
```

`markdown` is produced by readability-lxml (boilerplate strip) + markdownify. Images are kept as Markdown `![alt](url)`; scripts/styles/nav are dropped.

---

## `answer` — one-shot research with citations

**CLI**
```bash
python -m scripts.answer "<query>" [--top-k 3] [--engine auto] [--json]
```

**Python**
```python
from scripts.answer import answer
result = answer(query, top_k=3, engine="auto")
```

**Input**

| Field | Type | Default |
|---|---|---|
| `query` | str | — |
| `top_k` | int | `3` (fetches `top_k * 2` and keeps the best-parsed `top_k`) |
| `engine` | str | `"auto"` |

**Output**
```json
{
  "query": "what is the context window of claude sonnet 4.6",
  "answer": "Claude Sonnet 4.6 supports a 200,000 token context window. [1] Anthropic exposes 1M-token context as a beta header on the API. [2]",
  "citations": [
    {"n": 1, "url": "https://...", "title": "Models — Anthropic", "snippet": "..."},
    {"n": 2, "url": "https://...", "title": "Long context — Anthropic", "snippet": "..."}
  ],
  "took_ms": 4120
}
```

**Synthesis is extractive by default.** Every sentence in `answer` is picked verbatim from one of the fetched pages, scored by IDF-weighted term overlap with the query, deduped by shingle, and annotated with `[n]` citations. For fluent LLM synthesis, override `answer.synthesize(query, docs, max_sentences)` — the function is kept small and the docstring explains the expected return shape.

---

## `crawl` — bounded site crawler / mapper

**CLI**
```bash
python -m scripts.crawl <seed-url> \
  [--mode crawl|map] \
  [--max-pages 50] [--max-depth 3] \
  [--same-host | --no-same-host] \
  [--ignore-robots] \
  [--concurrency 4] \
  [--no-content] \
  [--json]
```

**Python**
```python
from scripts.crawl import crawl
result = crawl(
    seed,
    mode="crawl",        # "map" = URLs only
    max_pages=50,
    max_depth=3,
    same_host=True,
    ignore_robots=False,
    concurrency=4,
    include_content=True,
)
```

**Input**

| Field | Type | Default | Notes |
|---|---|---|---|
| `seed` | str | — | Starting URL. |
| `mode` | str | `"crawl"` | `"map"` = just enumerate reachable URLs (no body parsing). |
| `max_pages` | int | `50` | Hard cap. The crawler always stops here. |
| `max_depth` | int | `3` | BFS depth from seed. 0 = seed only. |
| `same_host` | bool | `True` | When `False`, follows off-site links — use carefully. |
| `ignore_robots` | bool | `False` | Flip only when you own the site. |
| `concurrency` | int | `4` | Parallel fetches per BFS slice. |
| `include_content` | bool | `True` | Set `False` for a lightweight sitemap-only response. |

**Output**
```json
{
  "seed": "https://docs.example.com",
  "mode": "crawl",
  "pages": [
    {"url": "https://docs.example.com/", "depth": 0, "title": "Docs", "status": 200, "markdown": "..."}
  ],
  "sitemap": ["https://docs.example.com/", "https://docs.example.com/guide"],
  "took_ms": 9120
}
```

`sitemap` is always populated (sorted, deduped). `markdown` is omitted when `include_content=False` or when `mode="map"`.

---

## Shared conventions

- **Exit codes**: `0` on success (even when results are empty). CLI tools don't return non-zero for "no results found" — that's a valid answer, not an error.
- **Encoding**: All stdout output is UTF-8 (`ensure_ascii=False` on JSON).
- **Secrets**: Never accepted on the command line. Only `os.environ` — see `SKILL.md` for the list.
- **User-Agent**: Rotates within a small pool (`_http.py`). Override with `WEB_SEARCH_USER_AGENT`.
- **Timeouts**: 15s default, override with `WEB_SEARCH_TIMEOUT`.
- **Proxy**: Set `WEB_SEARCH_PROXY=http://host:port` for all outbound traffic.

## Error model

Library functions raise on transport/parsing errors; CLI tools catch and print. When scripting, wrap calls in try/except — the most common exceptions are:

| Exception | From | Meaning |
|---|---|---|
| `httpx.TimeoutException` | `_http.get` | Host didn't respond within the timeout budget. |
| `httpx.TransportError` | `_http.get` | DNS, TLS, connection reset. |
| `RuntimeError: --render requires playwright ...` | `extract(render=True)` | Install `playwright` + run `playwright install chromium`. |
| `MissingKeyError` | `engines.bing_api` | `BING_SEARCH_V7_KEY` not set — use a different engine. |
| `ValueError: unknown engine` | `search` | Typo in `--engine`. |
