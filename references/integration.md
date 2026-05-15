# Agent Framework Integration

Three ways to wire this skill into an agent, in increasing order of convenience. Pick whichever matches your framework's calling convention. The JSON tool schemas referenced below live in `assets/tool-schemas.json`.

---

## Option 1 — Subprocess (works with every framework)

Shell out to the CLI. Slowest (one Python startup per call) but zero-integration: no imports, no shared environment.

```python
import json
import subprocess

def search_tool(query: str, limit: int = 5) -> dict:
    proc = subprocess.run(
        ["python", "-m", "scripts.search", query, "--limit", str(limit), "--json"],
        cwd="/path/to/web-search",
        capture_output=True,
        text=True,
        timeout=30,
    )
    return json.loads(proc.stdout)
```

Good for: shell-based agent loops, Bash-native tool calling, language-agnostic setups.

---

## Option 2 — Import the functions directly (recommended for Python agents)

One import, one function call, no subprocess overhead. Only caveat: make sure the skill's `scripts/` package is on `sys.path` or install it into your venv.

```python
import sys
sys.path.insert(0, "/path/to/web-search")

from scripts.search import search
from scripts.extract import extract
from scripts.answer import answer
from scripts.crawl import crawl

hits = search("langgraph vs autogen", limit=5)
doc = extract(hits[0]["url"])
report = answer("why do people prefer langgraph?", top_k=3)
sitemap = crawl("https://langchain-ai.github.io/langgraph/", mode="map", max_pages=30)
```

Good for: LangChain, LangGraph, LlamaIndex, PydanticAI, custom Python harnesses.

---

## Option 3 — As OpenAI / Anthropic function-calling tools

Paste the schemas from `assets/tool-schemas.json` into your agent config. Each one is annotated with argument types and a natural-language description.

### OpenAI / Hermes / OpenClaw function-calling

```python
from openai import OpenAI

client = OpenAI()
with open("assets/tool-schemas.json") as f:
    tools = json.load(f)["openai"]

resp = client.chat.completions.create(
    model="gpt-4o",
    tools=tools,
    messages=[{"role": "user", "content": "Compare LangGraph and Autogen"}],
)

# When the model picks a tool, dispatch:
for call in resp.choices[0].message.tool_calls or []:
    name = call.function.name
    args = json.loads(call.function.arguments)
    result = dispatch(name, args)   # see "Dispatcher" below
```

### Anthropic tools

```python
import anthropic

with open("assets/tool-schemas.json") as f:
    tools = json.load(f)["anthropic"]

resp = anthropic.Anthropic().messages.create(
    model="claude-sonnet-4-6",
    max_tokens=4096,
    tools=tools,
    messages=[{"role": "user", "content": "Summarize the latest changes to LangGraph"}],
)
```

### Hermes (Nous Research) — YAML tool definitions

Hermes expects tool specs in its own format but the JSON schemas convert cleanly. Extract `parameters` from `tool-schemas.json:openai[*].function.parameters` and render as YAML.

### OpenClaw / LMStudio style agents

Same as OpenAI — use the `openai` schema block verbatim.

---

## Dispatcher (works with any of the above)

```python
def dispatch(name: str, args: dict) -> dict:
    if name == "search":
        return {"results": search(**args)}
    if name == "extract":
        return extract(**args)
    if name == "answer":
        return answer(**args)
    if name == "crawl":
        return crawl(**args)
    raise ValueError(f"unknown tool: {name}")
```

Tip: validate `args` against the JSON schema before calling — helps catch hallucinated field names early.

---

## Small-model gotchas

Agents powered by 7B-30B models tend to over-call `search` and under-call `extract`. In practice:

- Prime with **examples** in the system prompt: "Use `extract` on 2-3 of the most promising URLs, not all of them."
- Put **token budgets** on each tool's description: "returns up to 5 results" — models respect this.
- Prefer `answer` as the **one-shot** research tool for small models; they struggle to chain `search → extract → synthesize` on their own.
- Cap `crawl` hard via `max_pages=20` in the schema default — unleashed crawlers are how you get blocked.

---

## Worked example — research agent loop

Minimal loop: ask → search → extract top 3 → answer. This is essentially what `answer.py` already does, but open-coded so you can see the seams.

```python
def research(query: str, k: int = 3) -> dict:
    hits = search(query, limit=k * 2)
    docs = []
    for h in hits[:k * 2]:
        try:
            docs.append(extract(h["url"]))
        except Exception:
            continue
        if len(docs) >= k:
            break

    # Instead of extractive synthesis, hand the docs to your LLM:
    prompt = f"Answer '{query}' citing [n] for each claim. Sources:\n"
    for i, d in enumerate(docs, 1):
        prompt += f"[{i}] {d['title']}\n{d['markdown'][:2000]}\n\n"
    # llm.complete(prompt) → done.
```

---

## Deployment notes

- **Virtual environment:** `python -m venv .venv && .venv/bin/pip install -r scripts/requirements.txt`.
- **Docker:** base off `python:3.12-slim`, copy the skill, `pip install`, and set the `WEB_SEARCH_*` env vars at runtime.
- **Serverless:** `scripts/*` are pure Python and work on Lambda / Cloud Functions. Cold starts are dominated by `httpx` + `lxml` imports (~600ms). If you need sub-second responses, keep a warm container.
- **Offline testing:** record HTTP responses with `vcrpy` against each engine; replay in CI so layout drift fails loudly.

---

## When an agent misbehaves

Most issues trace back to one of three causes:

| Symptom | Likely cause | Fix |
|---|---|---|
| Agent returns empty answer for easy queries | Engine silently returning `[]` (DOM drift) | Run `python -m scripts.search <q> --engine <each> --limit 3` to isolate which engine failed. Update selectors. |
| Agent runs `crawl` on a huge site and stalls | `max_pages` left at default | Lower the default in the tool schema to 20, raise only on explicit request. |
| Agent hallucinates sources | Small model not grounding on `markdown` | Force use of `answer` (which bakes citations in) instead of `search+extract`. |
| Rate limited after ~50 queries | Single IP, single UA | Set `WEB_SEARCH_PROXY`, or switch `--engine searxng`. |
