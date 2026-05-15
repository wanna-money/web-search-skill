"""Unit tests for scripts/_parsing.py — pure-logic helpers, no network."""

from __future__ import annotations

from scripts._parsing import is_chinese, normalize_url, squish, to_markdown


class TestNormalizeUrl:
    def test_empty_returns_empty(self):
        assert normalize_url("") == ""

    def test_plain_url_passes_through(self):
        assert normalize_url("https://example.com/path?q=1") == "https://example.com/path?q=1"

    def test_duckduckgo_redirect_unwrapped(self):
        href = "//duckduckgo.com/l/?uddg=https%3A%2F%2Fdocs.example.com%2Fguide&rut=xyz"
        assert normalize_url(href) == "https://docs.example.com/guide"

    def test_duckduckgo_redirect_with_base(self):
        href = "/l/?uddg=https%3A%2F%2Fdocs.example.com%2Fguide"
        assert normalize_url(href, base="https://duckduckgo.com/") == "https://docs.example.com/guide"

    def test_bing_redirect_unwrapped_a1_prefix(self):
        # base64("https://docs.example.com/bing-result") = aHR0cHM6Ly9kb2NzLmV4YW1wbGUuY29tL2JpbmctcmVzdWx0
        href = "https://www.bing.com/ck/a?!&&p=abc&u=a1aHR0cHM6Ly9kb2NzLmV4YW1wbGUuY29tL2JpbmctcmVzdWx0"
        assert normalize_url(href) == "https://docs.example.com/bing-result"

    def test_bing_redirect_bad_base64_returns_string(self):
        # malformed base64 — errors="ignore" means we still get a (possibly empty) string, not a crash
        href = "https://www.bing.com/ck/a?u=a1!!!notb64!!!"
        out = normalize_url(href)
        assert isinstance(out, str)

    def test_baidu_link_wrapper_kept_as_is(self):
        # Real Baidu /link?url= is a short-code, not a real URL — so we
        # intentionally keep the wrapper intact and let the caller's
        # follow_redirects resolve the 302 at fetch time.
        href = "http://www.baidu.com/link?url=abc123XYZ"
        assert normalize_url(href) == href

    def test_non_wrapper_baidu_url_left_alone(self):
        href = "https://www.baidu.com/s?wd=test"
        assert normalize_url(href) == href


class TestSquish:
    def test_collapses_runs_of_whitespace(self):
        assert squish("hello   world") == "hello world"

    def test_trims_edges(self):
        assert squish("  hi  ") == "hi"

    def test_handles_tabs_and_newlines(self):
        assert squish("a\t\nb\n\nc") == "a b c"

    def test_empty(self):
        assert squish("") == ""


class TestIsChinese:
    def test_empty_is_false(self):
        assert is_chinese("") is False

    def test_pure_english_false(self):
        assert is_chinese("hello world") is False

    def test_pure_chinese_true(self):
        assert is_chinese("搜索引擎") is True

    def test_mixed_majority_chinese_true(self):
        assert is_chinese("python 爬虫 教程") is True

    def test_mostly_english_with_one_cjk_false(self):
        assert is_chinese("hello world and 中") is False

    def test_one_cjk_char_below_minimum(self):
        assert is_chinese("中a") is False

    def test_two_cjk_chars_meets_minimum(self):
        assert is_chinese("中国") is True


class TestToMarkdownMetadata:
    """Regression: to_markdown must return str values in the metadata dict,
    never None. selectolax returns None for attributes that are present but
    valueless (e.g. `<meta content>` with no `="..."`), which used to leak
    through as `{"description": None}` and violate the schema contract."""

    def test_description_with_bare_content_attr_is_empty_string(self):
        html = (
            '<html><head><title>T</title>'
            '<meta name="description" content>'
            '</head><body><p>hi</p></body></html>'
        )
        _md, meta = to_markdown(html)
        assert meta["description"] == ""
        assert isinstance(meta["description"], str)

    def test_og_title_with_bare_content_falls_through_to_empty(self):
        # No <title>, og:title present but valueless — meta["title"] must
        # still be a string, never None.
        html = (
            '<html><head>'
            '<meta property="og:title" content>'
            '</head><body><p>hi</p></body></html>'
        )
        _md, meta = to_markdown(html)
        assert isinstance(meta["title"], str)

    def test_canonical_with_bare_href_is_absent_not_none(self):
        html = (
            '<html><head><title>T</title>'
            '<link rel="canonical" href>'
            '</head><body><p>hi</p></body></html>'
        )
        _md, meta = to_markdown(html, base_url="https://e.com/p/")
        # Valueless href = no canonical info, so key is simply omitted
        # (never stored as None).
        assert "canonical" not in meta or isinstance(meta["canonical"], str)

    def test_all_metadata_values_are_strings(self):
        html = (
            '<html><head><title>T</title>'
            '<meta name="description" content="hello world">'
            '<link rel="canonical" href="/abs">'
            '</head><body><p>hi</p></body></html>'
        )
        _md, meta = to_markdown(html, base_url="https://e.com/")
        for key, value in meta.items():
            assert isinstance(value, str), (key, type(value), value)
