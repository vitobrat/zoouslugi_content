"""Verify catalog identity and HTTP boundaries with real TLS on loopback."""

import hashlib
import socket
import ssl
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

import pytest

from pi_runtime import product_lookup as probe

HOST = "zoouslugi.com"
ADDRESS = "198.19.42.7"
QUERY = "Выгул  собаки (1 час)"
SERVICE = "/services/01234567-abcd-4567-89ab-0123456789ab"
CARD = (f"<article><a href=\"{SERVICE}\" aria-label=\"Открыть услугу Выгул\"></a>"
        "<h3>Выгул</h3></article>")


@pytest.fixture(scope="module")
def certificates():
    """Create a short-lived test CA and server certificates outside the source tree."""
    with TemporaryDirectory(prefix="catalog-tls-") as tmp:
        directory = Path(tmp)
        issue_certificates(directory)
        yield directory


def issue_certificates(directory):
    """Issue a test chain using the OpenSSL executable in the worker image."""

    def openssl(*args):
        subprocess.run(["openssl", *args], cwd=directory, check=True, timeout=10,
                       stdin=subprocess.DEVNULL, capture_output=True)

    key = ["-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes"]
    openssl("req", "-new", "-x509", *key, "-days", "1", "-subj", "/CN=Temporary catalog test CA",
            "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign",
            "-keyout", "ca.key", "-out", "ca.pem")
    openssl("req", "-new", *key, "-subj", "/CN=" + HOST, "-keyout", "server.key", "-out", "server.csr")
    for serial, (name, san) in enumerate([("valid", HOST), ("wrong", "example.invalid"), ("cn", "")], 1):
        extensions = "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\n"
        if san:
            extensions += "subjectAltName=DNS:" + san + "\n"
        (directory / "extensions").write_text(extensions)
        openssl("x509", "-req", "-in", "server.csr", "-CA", "ca.pem", "-CAkey", "ca.key",
                "-set_serial", str(serial), "-days", "1", "-extfile", "extensions", "-out", name + ".pem")


@pytest.mark.parametrize(("cert", "trust", "code", "state"), [
    ("valid", True, 200, "page"),
    ("valid", True, 200, "zero"),
    ("valid", True, 302, "error"),
    ("valid", False, 200, "error"),
    ("wrong", True, 200, "error"),
    ("cn", True, 200, "error"),
])
def test_catalog_https(monkeypatch, certificates, cert, trust, code, state):
    """Observe the handshake, then check what the peer actually received."""
    fragment = CARD if state == "page" else "<h2>Услуги не найдены</h2>"
    body = f"<html><body><p>Загружаем услуги…</p>{fragment}</body></html>".encode()
    location = "Location: https://example.invalid/elsewhere\r\n" if code == 302 else ""
    reply = (f"HTTP/1.1 {code} Test\r\n{location}Content-Type: text/html\r\n"
             f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n").encode() + body
    names, resolutions, targets, checks = [], [], [], []
    received = bytearray()
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(certificates / (cert + ".pem"), certificates / "server.key")
    server.set_servername_callback(lambda sock, name, ctx: names.append(name))
    connect = socket.socket.connect
    load = ssl.SSLContext.load_verify_locations

    def resolve(host, port, *, type):
        resolutions.append((host, port))
        assert (host, port, type) == (HOST, 443, socket.SOCK_STREAM)
        return [(socket.AF_INET, type, 6, "", (ADDRESS, 443))]

    def route(sock, target):
        targets.append(target)
        assert targets == [(ADDRESS, 443)]
        return connect(sock, listener.getsockname())

    def roots(ctx, *, cafile):
        assert cafile == "/etc/ssl/certs/ca-certificates.crt" and Path(cafile).is_file()
        assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname
        assert not ctx.hostname_checks_common_name and ctx.keylog_filename is None
        checks.append(cafile)
        load(ctx, cafile=cafile)
        if trust:
            load(ctx, cafile=certificates / "ca.pem")

    def peer():
        raw, _ = listener.accept()
        with raw:
            raw.settimeout(4)
            try:
                tls = server.wrap_socket(raw, server_side=True)
            except ssl.SSLError as exc:
                return exc.reason
            with tls:
                while b"\r\n\r\n" not in received:
                    chunk = tls.recv(4096)
                    if not chunk:
                        break
                    received.extend(chunk)
                    assert len(received) < 4096
                tls.sendall(reply)
        return "ok"

    # Even a locally trusted-looking environment variable must not add our test root.
    monkeypatch.setenv("SSL_CERT_FILE", str(certificates / "ca.pem"))
    monkeypatch.setenv("SSLKEYLOGFILE", str(certificates / "unexpected.log"))
    monkeypatch.setenv("HTTPS_PROXY", "http://example.invalid:8000")
    with socket.socket() as listener, ThreadPoolExecutor(max_workers=1) as pool:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(5)
        monkeypatch.setattr(socket, "getaddrinfo", resolve)
        monkeypatch.setattr(socket.socket, "connect", route)
        monkeypatch.setattr(ssl.SSLContext, "load_verify_locations", roots)
        observation = pool.submit(peer)
        result = probe.lookup(QUERY)
        handshake = observation.result(timeout=10)

    assert resolutions == [(HOST, 443)] and targets == [(ADDRESS, 443)]
    assert names == [HOST] and len(checks) == 1
    assert not (certificates / "unexpected.log").exists()
    path = "/services?" + urlencode({"query": QUERY, "offset": 0})
    assert result["query"] == QUERY and result["url"] == "https://" + HOST + path
    assert result["state"] == state
    if cert == "valid" and trust:
        assert handshake == "ok"
        assert received == (f"GET {path} HTTP/1.1\r\nHost: {HOST}\r\n"
                            "Accept: text/html\r\nAccept-Encoding: identity\r\n\r\n").encode()
    else:
        assert handshake and "ALERT" in handshake and not received
    if state == "error":
        assert set(result) == {"query", "url", "at", "state"}
    else:
        assert result["sha256"] == hashlib.sha256(body).hexdigest()
        expected = [{"title": "Выгул", "url": "https://" + HOST + SERVICE}] if state == "page" else []
        assert result["cards"] == expected
    print("loopback", cert, "trusted:", trust, handshake, "HTTP bytes:", len(received), "state:", state)
