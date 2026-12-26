"""Exercise the lookup over synthetic HTTP responses without a network."""

import hashlib
import http.client
import io
import json
import socket
import ssl
from datetime import datetime
from unittest.mock import MagicMock, Mock
from urllib.parse import parse_qsl, urlsplit

import pytest

from pi_runtime import product_lookup as probe

PATH = "/services/11111111-2222-3333-4444-555555555555"
LOADING = "<p>Загружаем услуги...</p>"
ZERO = "<h2>Услуги не найдены</h2>"
CARD = (f"<article><a href=\"{PATH}\" aria-label=\"Открыть услугу Выгул\"></a>"
        "<h3>Выгул</h3><span>Посторонние данные</span></article>")


def page(fragment):
    return f"<html><body>{fragment}</body></html>".encode()


@pytest.fixture
def transport(monkeypatch):
    """Run the standard HTTP decoder over bytes instead of opening a socket."""
    factory = Mock()
    factory.resolve = Mock(return_value=[(None, None, None, None, ("8.8.8.8", 443))])
    factory.socket = MagicMock()
    factory.wrap = Mock()
    monkeypatch.setattr(socket, "getaddrinfo", factory.resolve)
    monkeypatch.setattr(socket, "socket", factory.socket)

    def wrap(context, raw, *, server_hostname):
        assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
        return factory.wrap(raw, server_hostname=server_hostname)

    monkeypatch.setattr(ssl.SSLContext, "wrap_socket", wrap)

    def reply(body, status=200, headers=""):
        stream = io.BytesIO(f"HTTP/1.1 {status} Test\r\n{headers}\r\n".encode() + body)
        factory.wrap.return_value.makefile.return_value = stream
        return stream

    factory.reply = reply
    return factory


def test_literal_query_and_title_evidence(transport):
    query = "Вычёсывание  «Кошка» (1 час). Район"
    second = CARD.replace("555555555555", "000000000000")
    body = page(LOADING + CARD + second)
    transport.reply(body, headers=f"Content-Type: text/html; charset=utf-8\r\nContent-Length: {len(body)}\r\n")
    result = probe.lookup(query)
    assert result["state"] == "page" and result["query"] == query
    assert result["sha256"] == hashlib.sha256(body).hexdigest()
    assert datetime.fromisoformat(result["at"]).utcoffset().total_seconds() == 0
    url = urlsplit(result["url"])
    assert (url.scheme, url.netloc, url.path, url.fragment) == ("https", "zoouslugi.com", "/services", "")
    assert parse_qsl(url.query) == [("query", query), ("offset", "0")]
    assert result["cards"] == [{"url": "https://zoouslugi.com" + path, "title": "Выгул"}
                               for path in (PATH, PATH.replace("555555555555", "000000000000"))]
    assert "Посторонние" not in json.dumps(result, ensure_ascii=False)
    transport.resolve.assert_called_once_with("zoouslugi.com", 443, type=socket.SOCK_STREAM)
    raw = transport.socket.return_value.__enter__.return_value
    raw.settimeout.assert_called_once_with(5)
    raw.connect.assert_called_once_with(("8.8.8.8", 443))
    transport.wrap.assert_called_once_with(raw, server_hostname="zoouslugi.com")
    wire = transport.wrap.return_value.sendall
    wire.assert_called_once()
    assert wire.call_args.args[0].decode().splitlines() == [
        "GET /services?" + url.query + " HTTP/1.1", "Host: zoouslugi.com",
        "Accept: text/html", "Accept-Encoding: identity", ""]
    transport.wrap.return_value.close.assert_called_once()


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.1", "169.254.1.1", "::1", "ff02::1", "::ffff:127.0.0.1"])
def test_mixed_dns_fails_closed(transport, address):
    transport.resolve.return_value.append((None, None, None, None, (address, 443)))
    assert probe.lookup("Няня")["state"] == "error"
    transport.socket.assert_not_called()
    transport.wrap.assert_not_called()


def test_navigation_is_not_a_card_and_nbsp_is_preserved(transport):
    fragment = "<a href=\"/services/map\">Карта</a>" + CARD.replace("Выгул", "Выгул&nbsp;собак")
    transport.reply(page(fragment), headers="Content-Type: text/html\r\n")
    assert probe.lookup("Выгул")["cards"][0]["title"] == "Выгул\u00a0собак"


@pytest.mark.parametrize("query", [
    None, "", " ", "К" * 81, "12", "Кот\n", "Кот\tпёс", "Кот\u200b", " Кот", "Кот ",
    "https://example.org", "сайт.рф", "Кот&offset=2", "Кот%20", "Кот#1", "Кот?x", "Кот/пёс",
    "Выгул 999 123 45 67", "ул. Примерная 2", "пароль кот", "Кот@example.org", "Bearer example",
])
def test_rejection_precedes_io_without_echo(transport, query):
    result = probe.lookup(query)
    assert set(result) == {"at", "state"} and result["state"] == "error"
    transport.resolve.assert_not_called()


@pytest.mark.parametrize(("fragment", "state"), [
    (LOADING, "loading"), (LOADING + ZERO, "zero"), (ZERO, "zero"), (LOADING + CARD, "page"),
    ("", "error"), ("<script>Загружаем услуги...</script>", "error"), ("<p>Услуги не найдены</p>", "error"),
    (ZERO + CARD, "error"), (ZERO + ZERO, "error"), (CARD + CARD, "error"), ("<article></article>", "error"),
    (CARD.replace(PATH, "https://example.org" + PATH), "error"), (CARD.replace(PATH, PATH + "?x"), "error"),
    (CARD.replace("Выгул", "Иное", 1), "error"), (CARD.replace("Выгул", "Выгул 999 123 45 67"), "partial"),
    (CARD.replace("Выгул", "А" * 241), "error"), (CARD.replace("Выгул", "Кот@example.org"), "partial"),
    (CARD.replace("</h3>", "</h3><h3>Кот</h3>"), "error"), (ZERO + f"<a href=\"{PATH}\"></a>", "error"),
])
def test_states_and_ambiguity(transport, fragment, state):
    transport.reply(page(fragment), headers="Content-Type: text/html\r\n")
    result = probe.lookup("Няня")
    assert result["state"] == state
    assert ("sha256" in result) == (state != "error")
    assert ("cards" in result) == (state in {"zero", "page", "partial"})
    assert (result.get("cards") == []) == (state in {"zero", "partial"})


def test_chunked_and_page_boundary(transport):
    for count, state in ((12, "page"), (13, "error")):
        body = page("".join(CARD.replace("555555555555", f"{i:012d}") for i in range(count)))
        wire = f"{len(body):x}\r\n".encode() + body + b"\r\n0\r\n\r\n"
        transport.reply(wire, headers="Content-Type: text/html\r\nTransfer-Encoding: chunked\r\n")
        assert probe.lookup("Выгул")["state"] == state


@pytest.mark.parametrize(("status", "headers"), [
    (302, "Location: https://example.org/\r\n"), (307, "Location: /services\r\n"),
    (204, ""), (206, ""), (404, ""), (500, ""), (200, "Content-Encoding: gzip\r\n"),
    (200, "Content-Length: 3000000\r\n"), (200, "Content-Length: 12\r\nContent-Length: 13\r\n"),
])
def test_no_redirect_or_unbounded_read(transport, status, headers):
    stream = transport.reply(page(ZERO), status, "Content-Type: text/html\r\n" + headers)
    stream.close = Mock()
    remaining = len(page(ZERO))
    assert probe.lookup("Няня")["state"] == "error"
    assert len(stream.read()) == remaining
    transport.wrap.return_value.sendall.assert_called_once()


def test_no_partial_success_or_error_leak(transport):
    for body, headers in [(page(ZERO), "Content-Type: application/json\r\n"),
                          (page(ZERO), "Content-Type: text/html\r\nContent-Length: 1024\r\n"),
                          (page(ZERO)[:-7], "Content-Type: text/html\r\n"),
                          (page(ZERO) + b" " * probe.MAX_BYTES, "Content-Type: text/html\r\n"),
                          (b"\xff</html>", "Content-Type: text/html\r\n")]:
        transport.reply(body, headers=headers)
        assert probe.lookup("Няня")["state"] == "error"
    for error in (TimeoutError, ssl.SSLError, http.client.IncompleteRead):
        transport.wrap.return_value.makefile.return_value = Mock()
        transport.wrap.return_value.makefile.return_value.readline.side_effect = error(b"internal")
        result = probe.lookup("Няня")
        assert result["state"] == "error" and "internal" not in str(result)
        assert set(result) == {"state", "query", "url", "at"}
