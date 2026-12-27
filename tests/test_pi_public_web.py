"""Verify independent search result parsing and public URL boundaries."""

import socket
from types import SimpleNamespace

import pytest

from pi_runtime import public_web, reference_browser


def test_search_returns_public_result_links_from_lite(monkeypatch):
    seen = []

    def fake_fetch(url):
        seen.append(url)
        return """<a class="result-link" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fpython.org%2F">Python <b>docs</b></a>"""

    monkeypatch.setattr(public_web, "fetch", fake_fetch)
    assert public_web.search("python docs")["results"] == [{"title": "Python docs", "url": "https://python.org/"}]
    assert len(seen) == 1


def test_search_reports_second_index_for_unavailable_first(monkeypatch):
    replies = iter(["<html>Unavailable</html>", "<rss><channel><item><title>A</title><link>https://example.org/</link></item></channel></rss>"])
    monkeypatch.setattr(public_web, "fetch", lambda _: next(replies))
    result = public_web.search("test")
    assert result["source"] == "Bing" and result["results"][0]["url"] == "https://example.org/"


def test_fetch_rejects_nonpublic_dns_before_curl(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("127.0.0.1", 80))])
    monkeypatch.setattr(public_web.subprocess, "run", lambda *a, **k: pytest.fail("No network call expected"))
    with pytest.raises(ValueError, match="публичные"):
        public_web.fetch("http://example.test/")


@pytest.mark.parametrize("url", [
    "https://zoouslugi.com/", "https://My.Zoouslugi.COM.:443/x", "https://a.b.zoouslugi.com/",
    "https://sub.ｚoouslugi。com/", "https://z%6Fouslugi.com/",
    "https://example.org/https%3A%2F%2Fzoouslugi%2Ecom/", "https://example.org/?q=%257Aoouslugi%252ecom",
    "https://r.jina.ai/https://example.org/",
])
def test_offline_urls_stop_before_dns_and_browser(url, tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("No network or process expected")

    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(public_web.subprocess, "run", forbidden)
    monkeypatch.setattr(reference_browser, "_open", forbidden)
    with pytest.raises(ValueError):
        public_web.fetch(url)
    with pytest.raises(ValueError):
        reference_browser.inspect(url, tmp_path)


def test_redirect_is_checked_before_second_lookup(monkeypatch):
    seen = []

    def resolve(host, *args, **kwargs):
        seen.append(host)
        return [(0, 0, 0, "", ("93.184.216.34", 443))]

    def respond(command, **kwargs):
        assert command[-1] == "https://example.org/" and "--location" not in command
        return SimpleNamespace(stdout=b"\n302\t//m.zoouslugi.com/path")

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(public_web.subprocess, "run", respond)
    with pytest.raises(ValueError, match="локальных"):
        public_web.fetch("https://example.org/")
    assert seen == ["example.org"]


def test_results_hide_offline_links_after_unwrapping(monkeypatch):
    replies = iter([
        """<a class="result-link" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fzoouslugi.com">Local</a>""",
        """<rss><channel><item><link>https://my.zoouslugi.com/</link></item>
        <item><link>https://www.instagram.com/gavs.app/</link></item></channel></rss>""",
    ])
    monkeypatch.setattr(public_web, "fetch", lambda _: next(replies))
    assert public_web.search("gavs")["results"] == [{"url": "https://www.instagram.com/gavs.app/", "title": None}]
