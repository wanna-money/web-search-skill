"""Tests for scripts.answer.synthesize — the extractive sentence-picking core."""

from __future__ import annotations

from scripts.answer import _sentences, _tokens, synthesize


def _doc(url: str, markdown: str, title: str = "T", final_url: str | None = None) -> dict:
    return {
        "url": url,
        "final_url": final_url,
        "title": title,
        "markdown": markdown,
        "metadata": {"description": ""},
    }


def test_tokens_lowercases_and_splits():
    assert _tokens("Hello, World 2024") == ["hello", "world", "2024"]


def test_tokens_handles_cjk():
    toks = _tokens("搜索 engine")
    assert "搜" in toks and "索" in toks and "engine" in toks


def test_tokens_covers_cjk_ext_a():
    # Regression: the _TOKEN regex must match the full CJK range used by
    # is_chinese() — U+3400..U+9FFF. Otherwise a query of only Ext-A chars
    # is routed to baidu (is_chinese=True) but yields zero tokens here,
    # producing an empty answer with no explanation.
    toks = _tokens("㐀㐁㐂")
    assert toks == ["㐀", "㐁", "㐂"]


def test_sentences_drops_too_short_and_too_long():
    # 10-char sentence → dropped (<30). 600-char sentence → dropped (>500).
    text = "Hi there. " + "A" * 40 + ". " + "B" * 600 + "."
    sents = _sentences(text)
    assert len(sents) == 1
    assert "A" * 40 in sents[0]


def test_synthesize_picks_overlapping_sentences_and_cites():
    docs = [
        _doc(
            "https://a",
            "The quick brown fox jumps over the lazy dog repeatedly. "
            "Unrelated content about weather in Paris today morning.",
        ),
        _doc(
            "https://b",
            "Foxes are mammals that hunt small prey in forests and fields. "
            "Nothing about sports here at all in this passage.",
        ),
    ]
    text, cites = synthesize("fox hunt prey", docs, max_sentences=3)
    assert text
    nums = [c["n"] for c in cites]
    assert nums == list(range(1, len(nums) + 1))
    for c in cites:
        assert f"[{c['n']}]" in text


def test_synthesize_no_query_terms_returns_empty():
    docs = [_doc("https://a", "Some text here that is long enough to qualify as a sentence.")]
    text, cites = synthesize("", docs)
    assert text == ""
    assert cites == []


def test_synthesize_shingle_dedup_drops_near_duplicates():
    sent = "Pythagoras theorem states the square of the hypotenuse equals sum of squares."
    docs = [_doc("https://a", sent + " " + sent), _doc("https://b", sent)]
    text, _cites = synthesize("Pythagoras hypotenuse theorem", docs, max_sentences=5)
    n_markers = text.count("[")
    assert n_markers == 1


def test_synthesize_max_sentences_cap():
    paragraphs = [
        f"Topic sentence number {i} about pythons and programming languages here."
        for i in range(10)
    ]
    docs = [_doc(f"https://d{i}", p) for i, p in enumerate(paragraphs)]
    text, cites = synthesize("pythons programming", docs, max_sentences=3)
    assert text.count("[") <= 3
    assert len(cites) <= 3


def test_synthesize_citation_uses_final_url_when_present():
    docs = [
        _doc(
            "https://short",
            "Widgets are small components that handle user interaction on web pages often.",
            final_url="https://final.example.com/page",
        )
    ]
    _text, cites = synthesize("widgets interaction", docs)
    assert cites
    assert cites[0]["url"] == "https://final.example.com/page"


def test_synthesize_only_picked_docs_appear_in_citations():
    docs = [
        _doc("https://a", "Databases store rows and columns of structured data reliably every day."),
        _doc("https://b", "Completely unrelated passage about the solar system and planetary orbits."),
    ]
    _text, cites = synthesize("databases rows columns", docs)
    urls = [c["url"] for c in cites]
    assert "https://a" in urls
    assert "https://b" not in urls


def test_answer_skips_hits_missing_url(monkeypatch):
    """Regression: `answer()` previously did `pool.submit(_safe_extract, h["url"])`,
    which raised KeyError if any hit dict was missing or had an empty
    `url` (a malformed hit from one engine could crash the whole answer
    pipeline). The fix should skip such hits silently."""
    import scripts.answer as answer_mod

    extracted_urls: list[str] = []

    def fake_search(query, *, engine="auto", limit=10):
        return [
            {"title": "ok", "url": "https://good.example.com/", "snippet": "s"},
            {"title": "bad-missing-key", "snippet": "s"},
            {"title": "bad-empty", "url": "", "snippet": "s"},
            {"title": "bad-none", "url": None, "snippet": "s"},
        ]

    def fake_extract(url):
        extracted_urls.append(url)
        return {
            "url": url,
            "final_url": url,
            "title": "T",
            "markdown": "Widgets are small components that handle interaction on web pages every day.",
            "metadata": {"description": ""},
            "status": 200,
        }

    monkeypatch.setattr(answer_mod, "search", fake_search)
    monkeypatch.setattr(answer_mod, "extract", fake_extract)

    result = answer_mod.answer("widgets interaction", top_k=2)
    assert extracted_urls == ["https://good.example.com/"]
    assert result["query"] == "widgets interaction"
