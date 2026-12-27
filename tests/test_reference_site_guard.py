"""Keep calls to the product site and remote readers out of discovery."""

import socket

import pytest

refs = pytest.importorskip("pi_runtime.instagram_reference")


@pytest.fixture(autouse=True)
def forbid_io(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("No network or index call is expected")

    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(refs, "DDGS", forbidden)
    monkeypatch.setattr(refs.requests, "get", forbidden)


@pytest.mark.parametrize("target", [
    "https://zoouslugi.com/",
    "https://My.Zoouslugi.Com.:443/login",
    "https://a.b.zoouslugi.com/path",
    "https://example.org/?dest=https%253A%252F%252Fmy.zoouslugi%252Ecom",
    "https://example.org/https://a.zoouslugi。com/",
    "https://ｚoo\u00aduslugi.com/",
    "https://r.jina.ai/https://example.org/redirect",
])
def test_local_only_before_index_and_network(target):
    assert refs.result_url({"href": target}) == ""
    assert not refs.public_article(target)
    for kind in ("web", "p", "reel"):
        with pytest.raises(ValueError, match="локальные"):
            refs.search("site:" + target, kind, compare=True)
    with pytest.raises(ValueError):
        refs.read_article(target)
    with pytest.raises(ValueError):
        refs.fetch_media("https://scontent.cdninstagram.com/x?url=" + target, 500)


def test_remote_reader_cannot_follow_unseen_redirects():
    assert refs.public_article("https://example.org/ad")
    with pytest.raises(ValueError, match="отключено"):
        refs.read_article("https://example.org/ad")
