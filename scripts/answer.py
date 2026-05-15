"""Grounded one-shot answer pipeline. Tavily `answer=true` / Exa `/answer` equivalent.

Strategy (extractive, no LLM required by default):

1. `search(query, limit=top_k*2)` — over-fetch so we can drop duds.
2. `extract(url)` on the top-k candidates in parallel.
3. Score each sentence by query-term overlap (IDF-weighted over the
   fetched corpus) with a light positional prior.
4. Pick the top N sentences, dedup by shingle, stitch into an answer with
   [n] citations.

This is not as fluent as LLM synthesis but it's grounded-by-construction:
every sentence in the answer comes verbatim from a cited source. If you
want fluency, override `synthesize()` — see the docstring — to call your
model of choice on the extracted sources.
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import math
import re
import sys
import time

from scripts.extract import extract
from scripts.search import search

_SENT_SPLIT = re.compile(r"(?<=[.!?。！？])\s*(?=[A-Z㐀-鿿])")
# CJK range must match `is_chinese` (U+3400..U+9FFF) — otherwise a query
# containing Ext-A chars is routed to baidu (is_chinese=True) but yields
# zero tokens here, producing an empty answer with no explanation.
_TOKEN = re.compile(r"[A-Za-z0-9_]+|[㐀-鿿]")

# Tiny stopword list — these words appear in nearly every English doc so
# their IDF never differentiates sentences. Keeping the list small
# deliberately: aggressive stopword stripping hurts technical queries
# where "of", "for" carry meaning in phrase context. Chinese doesn't need
# the equivalent here because single-char CJK tokens already act as
# strong discriminators.
_STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from",
    "has", "have", "he", "in", "is", "it", "its", "of", "on", "or",
    "that", "the", "this", "to", "was", "were", "will", "with",
})


def _tokens(text: str) -> list[str]:
    return [t.lower() for t in _TOKEN.findall(text)]


def _sentences(text: str) -> list[str]:
    parts = [s.strip() for s in _SENT_SPLIT.split(text) if s.strip()]
    # Drop very short / very long — usually list bullets or raw dumps.
    return [s for s in parts if 30 <= len(s) <= 500]


def synthesize(query: str, docs: list[dict], *, max_sentences: int = 5) -> tuple[str, list[dict]]:
    """Extractive synthesis. Override this function for LLM-based answers:
    accept (query, docs, max_sentences) and return (answer_text, citations)."""
    q_terms = set(_tokens(query)) - _STOPWORDS
    if not q_terms:
        return "", []

    df: dict[str, int] = {}
    for d in docs:
        for t in set(_tokens(d.get("markdown", ""))):
            df[t] = df.get(t, 0) + 1
    n_docs = max(len(docs), 1)

    def idf(term: str) -> float:
        return math.log((n_docs + 1) / (df.get(term, 0) + 1)) + 1.0

    candidates: list[tuple[float, str, int]] = []
    for i, d in enumerate(docs):
        sents = _sentences(d.get("markdown", ""))
        for pos, s in enumerate(sents):
            s_terms = set(_tokens(s))
            overlap = q_terms & s_terms
            if not overlap:
                continue
            score = sum(idf(t) for t in overlap) * (1.0 / (1.0 + pos * 0.02))
            candidates.append((score, s, i))

    candidates.sort(key=lambda c: c[0], reverse=True)

    picked: list[tuple[str, int]] = []
    seen_shingles: set[frozenset[str]] = set()
    for _score, sent, i in candidates:
        shingle = frozenset(_tokens(sent)[:12])
        if shingle in seen_shingles:
            continue
        seen_shingles.add(shingle)
        picked.append((sent, i))
        if len(picked) >= max_sentences:
            break

    used_docs: dict[int, int] = {}
    lines: list[str] = []
    for sent, i in picked:
        if i not in used_docs:
            used_docs[i] = len(used_docs) + 1
        lines.append(f"{sent} [{used_docs[i]}]")
    answer_text = " ".join(lines)

    citations: list[dict] = []
    for idx, cite_num in sorted(used_docs.items(), key=lambda kv: kv[1]):
        d = docs[idx]
        citations.append(
            {
                "n": cite_num,
                "url": d.get("final_url") or d.get("url"),
                "title": d.get("title"),
                "snippet": d.get("metadata", {}).get("description") or "",
            }
        )
    return answer_text, citations


def _safe_extract(url: str) -> dict | None:
    try:
        doc = extract(url)
    except Exception:
        return None
    # A 4xx/5xx response still produces a dict (we got *some* HTML back,
    # often a Cloudflare challenge or a 404 template). Feeding that into
    # the extractive synthesizer creates bogus citations — drop them.
    if (doc.get("status") or 0) >= 400:
        return None
    return doc


def answer(query: str, *, top_k: int = 3, engine: str = "auto") -> dict:
    t0 = time.time()
    hits = search(query, engine=engine, limit=top_k * 2)

    # Manual pool management (not `with`) so we can cancel pending futures
    # the moment we have enough docs — `with` waits for every submitted
    # future regardless, which adds 50%+ latency for the common case where
    # a couple of extracts are enough.
    docs: list[dict] = []
    pool = cf.ThreadPoolExecutor(max_workers=min(len(hits) or 1, 6))
    try:
        # `h["url"]` raises KeyError if an engine produces a malformed hit
        # (missing or empty `url`). One bad row from one engine shouldn't
        # crash the whole answer pipeline — skip silently and keep going.
        futures = []
        for h in hits:
            url = h.get("url")
            if not url:
                continue
            futures.append(pool.submit(_safe_extract, url))
        for fut in cf.as_completed(futures):
            doc = fut.result()
            if doc:
                docs.append(doc)
            if len(docs) >= top_k:
                break
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    text, citations = synthesize(query, docs)
    return {
        "query": query,
        "answer": text,
        "citations": citations,
        "took_ms": int((time.time() - t0) * 1000),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="answer", description="Grounded answer with citations.")
    parser.add_argument("query")
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--engine", default="auto")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    result = answer(args.query, top_k=args.top_k, engine=args.engine)
    if args.json:
        json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
        return 0
    print(result["answer"] or "(no answer)")
    print("\nSources:")
    for c in result["citations"]:
        print(f"  [{c['n']}] {c['title']}  {c['url']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
