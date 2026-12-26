"""Verify the worker-only catalog route at the DNS, TLS and HTTP boundaries."""

import socket
import ssl
from urllib.parse import urlencode

import pytest

from pi_runtime import product_lookup as probe
from test_product_lookup import ZERO, page, transport


IP = "198.19.11.25"
PUBLIC = "8.8.8.8"
QUERY = "Вычёсывание  «Кошка» (1 час)"


def answers(*ips):
    return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))
            for ip in ips]


@pytest.mark.parametrize("ips", [
    (), ("198.18.255.255",), ("198.19.0.0",), ("198.19.255.255",), ("::ffff:198.19.11.25",),
    (IP, PUBLIC), (PUBLIC, IP), (IP, "198.20.0.1"), (IP, "198.18.1.1"), ("127.0.0.1", IP),
    (IP, "169.254.169.254"), (IP, "10.0.0.1"), (IP, "::1"), (IP, "ff02::1"), (IP, "invalid"),
])
def test_unexpected_or_mixed_routes_make_no_connection(transport, ips):
    transport.resolve.return_value = answers(*ips)
    assert probe.lookup(QUERY)["state"] == "error"
    transport.resolve.assert_called_once_with("zoouslugi.com", 443, type=socket.SOCK_STREAM)
    transport.socket.assert_not_called()
    transport.wrap.assert_not_called()


@pytest.mark.parametrize("ips", [
    ("198.19.0.1",), ("198.19.255.254",), (IP, IP), (IP, "198.19.11.26"), (PUBLIC,),
])
def test_only_pinned_socket_receives_literal_request(transport, monkeypatch, tmp_path, ips):
    for key in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY"):
        monkeypatch.setenv(key, "http://example.invalid:8000")
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "missing"))
    monkeypatch.setenv("SSL_CERT_DIR", str(tmp_path))
    monkeypatch.setenv("SSLKEYLOGFILE", str(tmp_path / "unused"))
    transport.resolve.side_effect = [answers(*ips), answers("127.0.0.1")]
    transport.reply(page(ZERO), headers="Content-Type: text/html\r\n")
    wrap = ssl.SSLContext.wrap_socket

    def handshake(context, raw, *, server_hostname):
        assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
        assert not context.hostname_checks_common_name and context.cert_store_stats()["x509_ca"] > 0
        assert context.keylog_filename is None
        transport.wrap.return_value.sendall.assert_not_called()
        return wrap(context, raw, server_hostname=server_hostname)

    monkeypatch.setattr(ssl.SSLContext, "wrap_socket", handshake)
    result = probe.lookup(QUERY)
    assert result["state"] == "zero" and result["cards"] == []
    transport.resolve.assert_called_once_with("zoouslugi.com", 443, type=socket.SOCK_STREAM)
    transport.socket.assert_called_once_with(socket.AF_INET, socket.SOCK_STREAM)
    raw = transport.socket.return_value.__enter__.return_value
    raw.connect.assert_called_once_with((ips[0], 443))
    raw.sendall.assert_not_called()
    transport.wrap.assert_called_once_with(raw, server_hostname="zoouslugi.com")
    send = transport.wrap.return_value.sendall
    send.assert_called_once()
    path = "/services?" + urlencode({"query": QUERY, "offset": 0})
    assert result["url"] == "https://zoouslugi.com" + path
    assert send.call_args.args[0].decode().splitlines() == [
        "GET " + path + " HTTP/1.1", "Host: zoouslugi.com", "Accept: text/html", "Accept-Encoding: identity", ""]
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("failure", ["dns", "connect", "tls", "redirect", "trust"])
def test_failure_never_retries_or_changes_origin(transport, monkeypatch, failure):
    transport.resolve.return_value = answers(IP, "198.19.11.26")
    raw = transport.socket.return_value.__enter__.return_value
    if failure == "trust":
        monkeypatch.setattr(probe, "CA_FILE", "/nonexistent/catalog-ca.pem")
    elif failure == "dns":
        transport.resolve.side_effect = socket.gaierror("offline")
    elif failure == "connect":
        raw.connect.side_effect = TimeoutError
    elif failure == "tls":
        transport.wrap.side_effect = ssl.SSLCertVerificationError("untrusted")
    else:
        transport.reply(page(ZERO), 302, "Location: https://example.invalid/\r\nContent-Type: text/html\r\n")
    result = probe.lookup(QUERY)
    assert result["state"] == "error" and set(result) == {"query", "url", "at", "state"}
    assert transport.resolve.call_count == int(failure != "trust")
    assert raw.connect.call_count == int(failure not in {"trust", "dns"})
    assert transport.wrap.call_count == int(failure in {"tls", "redirect"})
    raw.sendall.assert_not_called()
    assert transport.wrap.return_value.sendall.call_count == int(failure == "redirect")
