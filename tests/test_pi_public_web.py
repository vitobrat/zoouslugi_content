"""Verify independent search result parsing and public URL boundaries."""

import socket

import pytest

from pi_runtime import public_web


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
