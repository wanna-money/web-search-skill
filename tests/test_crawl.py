"""Tests for scripts.crawl — BFS crawler + link discovery.

We monkeypatch `_fetch_one` to avoid real HTTP and feed a tiny synthetic
site so BFS/depth/max-pages behaviour is verifiable.
"""

from __future__ import annotations

from scripts.crawl import _SKIP_EXTENSIONS, _discover_links, _same_host, crawl


# ---------- _same_host ----------

def test_same_host_matches_exact():
    assert _same_host("https://example.com/a", "https://example.com/b") is True


def test_same_host_different_subdomain_is_false():
    assert _same_host("https://a.example.com", "https://b.example.com") is False


def test_same_host_scheme_change_still_same_host():
    assert _same_host("https://example.com/", "http://example.com/x") is True


# ---------- _discover_links ----------

def test_discover_links_strips_fragments_and_filters_schemes():
    html = """
    <a href="/page#section">frag</a>
    <a href="javascript:void(0)">js</a>
    <a href="mailto:a@b.c">mail</a>
    <a href="tel:+100">tel</a>
    <a href="#top">hash</a>
    <a href="https://other.example.com/x">abs</a>
    <a href="/local">local</a>
    """
    links = _discover_links(html, "https://site.example.com/seed")
    assert "https://site.example.com/page" in links
    assert "https://other.example.com/x" in links
    assert "https://site.example.com/local" in links
    for bad in ("javascript:", "mailto:", "tel:"):
        assert not any(link.startswith(bad) for link in links)


def test_discover_links_skips_binary_extensions():
    html = """
    <a href="/doc.pdf">pdf</a>
    <a href="/image.PNG">png</a>
    <a href="/archive.zip">zip</a>
    <a href="/page.html">html</a>
    <a href="/noext">ext-less</a>
    """
    links = _discover_links(html, "https://s.example.com/")
    assert "https://s.example.com/page.html" in links
    assert "https://s.example.com/noext" in links
    for ext in (".pdf", ".png", ".zip"):
        assert not any(link.lower().endswith(ext) for link in links)


def test_discover_links_dedupes_within_page():
    html = '<a href="/x">1</a><a href="/x">2</a><a href="/x#frag">3</a>'
    links = _discover_links(html, "https://s.example.com/")
    assert links.count("https://s.example.com/x") == 1


def test_skip_extensions_are_lowercase_and_dotted():
    for ext in _SKIP_EXTENSIONS:
        assert ext == ext.lower()
        assert ext.startswith(".")


# ---------- crawl() end-to-end with fake fetcher ----------

def _site_html(links: list[str], body: str = "hi") -> str:
    anchors = "".join(f'<a href="{href}">{href}</a>' for href in links)
    return f"<html><head><title>t</title></head><body>{body}{anchors}</body></html>"


def test_crawl_respects_max_pages(monkeypatch):
    def fake_fetch(url):
        return (url, _site_html([url + "/a", url + "/b", url + "/c"]), "", 200)

    monkeypatch.setattr("scripts.crawl._fetch_one", fake_fetch)
    monkeypatch.setattr("scripts.crawl._robot_for", lambda seed: None)

    result = crawl(
        "https://site.example.com/",
        mode="map",
        max_pages=5,
        max_depth=10,
        ignore_robots=True,
        concurrency=2,
    )
    assert len(result["pages"]) <= 5
    assert result["mode"] == "map"
    assert result["seed"] == "https://site.example.com/"


def test_crawl_no_overshoot_with_high_concurrency(monkeypatch):
    """Regression: a batch of `concurrency` parallel fetches must not push
    pages past max_pages even when the outer while-loop only re-checks
    between batches. Previously a batch could overshoot by up to
    concurrency-1 pages because the hard cap was only applied at the top
    of the loop."""

    def fake_fetch(url):
        return (url, _site_html([url + "/a", url + "/b", url + "/c"]), "", 200)

    monkeypatch.setattr("scripts.crawl._fetch_one", fake_fetch)
    monkeypatch.setattr("scripts.crawl._robot_for", lambda seed: None)

    for mp in (3, 4, 7, 13):
        result = crawl(
            "https://s.example.com/",
            mode="map",
            max_pages=mp,
            max_depth=10,
            ignore_robots=True,
            concurrency=4,
        )
        assert len(result["pages"]) <= mp, (
            f"overshoot at max_pages={mp}: got {len(result['pages'])} pages"
        )


def test_crawl_respects_max_depth(monkeypatch):
    def fake_fetch(url):
        return (url, _site_html([url + "/next"]), "", 200)

    monkeypatch.setattr("scripts.crawl._fetch_one", fake_fetch)
    monkeypatch.setattr("scripts.crawl._robot_for", lambda seed: None)

    result = crawl(
        "https://site.example.com/",
        mode="map",
        max_pages=100,
        max_depth=2,
        ignore_robots=True,
        concurrency=1,
    )
    depths = [p["depth"] for p in result["pages"]]
    assert depths  # non-empty
    assert max(depths) <= 2
    assert len(result["pages"]) <= 3


def test_crawl_same_host_filter(monkeypatch):
    def fake_fetch(url):
        if url == "https://site.example.com/":
            return (
                url,
                _site_html(["https://site.example.com/inner", "https://evil.example.org/x"]),
                "",
                200,
            )
        return (url, _site_html([]), "", 200)

    monkeypatch.setattr("scripts.crawl._fetch_one", fake_fetch)
    monkeypatch.setattr("scripts.crawl._robot_for", lambda seed: None)

    result = crawl(
        "https://site.example.com/",
        mode="map",
        max_pages=50,
        max_depth=5,
        same_host=True,
        ignore_robots=True,
    )
    urls = {p["url"] for p in result["pages"]}
    assert "https://site.example.com/" in urls
    assert "https://site.example.com/inner" in urls
    assert not any("evil.example.org" in u for u in urls)


def test_crawl_map_mode_omits_markdown(monkeypatch):
    def fake_fetch(url):
        return (url, _site_html([]), "", 200)

    monkeypatch.setattr("scripts.crawl._fetch_one", fake_fetch)
    monkeypatch.setattr("scripts.crawl._robot_for", lambda seed: None)

    result = crawl("https://s.example.com/", mode="map", max_pages=1, ignore_robots=True)
    assert result["pages"]
    assert "markdown" not in result["pages"][0]


def test_crawl_no_content_flag_omits_markdown(monkeypatch):
    def fake_fetch(url):
        return (url, _site_html([]), "", 200)

    monkeypatch.setattr("scripts.crawl._fetch_one", fake_fetch)
    monkeypatch.setattr("scripts.crawl._robot_for", lambda seed: None)

    result = crawl(
        "https://s.example.com/",
        mode="crawl",
        max_pages=1,
        ignore_robots=True,
        include_content=False,
    )
    assert result["pages"]
    assert "markdown" not in result["pages"][0]


def test_crawl_tolerates_robots_can_fetch_exception(monkeypatch):
    """Regression: Python's stdlib RobotFileParser can succeed at read() but
    raise mid-crawl on can_fetch() — observed on robots.txt files with
    non-UTF8 bytes or control chars in User-agent lines. One bad rule
    must not kill the whole BFS; treat parser errors as 'allow' instead."""

    class ExplodingRobots:
        def can_fetch(self, ua, url):
            raise ValueError("synthetic robots.txt parser blowup")

    def fake_fetch(url):
        return (url, _site_html([]), "", 200)

    monkeypatch.setattr("scripts.crawl._fetch_one", fake_fetch)
    monkeypatch.setattr("scripts.crawl._robot_for", lambda seed: ExplodingRobots())

    result = crawl(
        "https://s.example.com/",
        mode="map",
        max_pages=3,
        max_depth=1,
        ignore_robots=False,
        concurrency=1,
    )
    assert result["pages"]
    assert result["pages"][0]["url"] == "https://s.example.com/"
