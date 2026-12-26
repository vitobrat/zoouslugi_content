"""Check one public service query without following links or accepting a URL."""

import hashlib
import http.client
import ipaddress
import json
import re
import signal
import socket
import ssl
import sys
from contextlib import closing
from datetime import UTC, datetime
from urllib.parse import urlencode

from lxml import etree, html

HOST = "zoouslugi.com"
ORIGIN = "https://" + HOST
CA_FILE = "/etc/ssl/certs/ca-certificates.crt"
# This diagnostic build alone supports the worker's synthetic DNS pool.
WORKER_POOL = ipaddress.IPv4Network("198.19.0.0/16")
MAX_BYTES = 2 << 20
SERVICE = re.compile(r"/services/[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")
QUERY = re.compile(r"[А-Яа-яЁё0-9 .,()\"«»„“”–—-]{1,80}")
PRIVATE = re.compile(
    r"[@<>\\]|://|\w\.[a-zа-яё]{2,}\b|[a-z0-9_-]{24,}|"
    r"\b(?:телефон|тел|почта|пароль|токен|адрес|улица|ул|домофон|квартира|кв|"
    r"token|bearer|password|cookie|secret|api[-_ ]?key)\b", re.I
)


def _connect(tls: ssl.SSLContext) -> ssl.SSLSocket:
    """Pin one address from a single route class and authenticate the fixed TLS name."""
    ips = [ipaddress.ip_address(row[4][0]) for row in socket.getaddrinfo(HOST, 443, type=socket.SOCK_STREAM)]
    public = all(ip.is_global and not ip.is_multicast and not ip.is_reserved for ip in ips)
    worker = all(ip in WORKER_POOL and ip not in (WORKER_POOL.network_address, WORKER_POOL.broadcast_address)
                 for ip in ips)
    if not ips or not (public or worker):
        raise ValueError("Unexpected catalog route")
    ip = next((ip for ip in ips if ip.version == 4), ips[0])
    with socket.socket(socket.AF_INET if ip.version == 4 else socket.AF_INET6, socket.SOCK_STREAM) as raw:
        raw.settimeout(5)
        raw.connect((str(ip), 443))
        return tls.wrap_socket(raw, server_hostname=HOST)


def _fetch(path: str) -> bytes:
    """Make one verified HTTPS request with no redirect or credential handling."""
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    tls.hostname_checks_common_name = False
    tls.load_verify_locations(cafile=CA_FILE)
    with closing(http.client.HTTPSConnection(HOST, timeout=5, context=tls)) as conn:
        conn.auto_open = False
        conn.sock = _connect(tls)
        conn.request("GET", path, headers={"Accept": "text/html", "Accept-Encoding": "identity"})
        with conn.getresponse() as response:
            length = response.getheader("Content-Length")
            transfer = response.getheader("Transfer-Encoding", "").lower()
            if (response.status != 200 or response.headers.get_content_type() != "text/html"
                    or response.getheader("Content-Encoding", "identity").lower() != "identity"
                    or transfer not in {"", "chunked"}):
                raise ValueError("Unexpected response")
            if length is not None and (transfer or not re.fullmatch("[0-9]{1,8}", length)
                                       or int(length) > MAX_BYTES):
                raise ValueError("Unexpected framing")
            body = response.read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES or (length is not None and len(body) != int(length)):
                raise ValueError("Invalid response size")
            return body


def _condition_hash(article, heading) -> str | None:
    """Fingerprint a complete first sentence on the same row, if present."""
    texts = iter(article.xpath(".//text()"))
    for text in texts:
        if text.is_text and text.getparent() is heading:
            break
    description = next((text.strip() for text in texts if text.strip()), "")
    first, stop, rest = description.partition(".")
    if (not stop or (rest and not rest.startswith(" ")) or first.startswith("Услуга организации это ")
            or not re.fullmatch(r"[А-ЯЁ][А-Яа-яЁёA-Za-z ,:;«»()—–-]{14,238}", first)
            or PRIVATE.search(first) or re.search(r"\b(?:телефон|адрес|почт|парол|токен)", first, re.I)):
        return None
    return hashlib.sha256((first + stop).encode()).hexdigest()


def _parse(body: bytes) -> dict:
    """Accept only confirmed titles or explicit, unambiguous catalog states."""
    if not body.rstrip().lower().endswith(b"</html>") or b"\0" in body:
        raise ValueError("Incomplete HTML")
    doc = html.fromstring(body.decode("utf-8"), parser=html.HTMLParser(no_network=True))
    for node in doc.xpath("//script|//style|//template|//noscript"):
        node.drop_tree()
    empty = doc.xpath("//h2[normalize-space(.)=\"Услуги не найдены\"]")
    articles = doc.xpath("//article")
    orphan = doc.xpath("//a[starts-with(@href, \"/services/\") and @href!=\"/services/map\" and not(ancestor::article)]")
    if len(articles) > 12 or orphan or doc.xpath("//article//article"):
        raise ValueError("Unexpected catalog structure")
    if empty:
        if articles or len(empty) != 1:
            raise ValueError("Ambiguous result")
        return {"state": "zero", "cards": []}
    if not articles:
        if any(s.strip() in {"Загружаем услуги...", "Загружаем услуги…"} for s in doc.xpath("//body//text()")):
            return {"state": "loading"}
        raise ValueError("Missing catalog")

    seen = set()
    visible = []
    for position, article in enumerate(articles, 1):
        anchors = article.xpath(".//a[starts-with(@href, \"/services/\")]")
        headings = article.xpath(".//h3")
        if len(anchors) != 1 or len(headings) != 1 or len(headings[0]):
            raise ValueError("Ambiguous service")
        path = anchors[0].get("href")
        title = headings[0].text or ""
        if (not SERVICE.fullmatch(path) or path in seen or not title.strip() or len(title) > 240
                or not title.replace("\u00a0", " ").isprintable()
                or anchors[0].get("aria-label") != "Открыть услугу " + title):
            raise ValueError("Unconfirmed title")
        seen.add(path)
        if PRIVATE.search(title) or sum(map(str.isdigit, title)) > 6:
            continue
        card = {"position": position, "url": ORIGIN + path, "title": title}
        if digest := _condition_hash(article, headings[0]):
            card["conditionSha"] = digest
        visible.append(card)
    if len(visible) != len(articles):
        return {"state": "partial", "total": len(articles), "cards": visible}
    for card in visible:
        del card["position"]
    return {"state": "page", "cards": visible}


def lookup(query: str) -> dict:
    """Return a timestamped first-page observation, never raw page or error text."""
    result = {"state": "error", "at": datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")}
    if (not isinstance(query, str) or not QUERY.fullmatch(query) or query != query.strip()
            or not re.search("[А-Яа-яЁё]", query) or PRIVATE.search(query) or sum(map(str.isdigit, query)) > 4):
        return result
    path = "/services?" + urlencode({"query": query, "offset": 0})
    result.update(query=query, url=ORIGIN + path)
    try:
        body = _fetch(path)
        observation = _parse(body)
        return {**result, **observation, "sha256": hashlib.sha256(body).hexdigest()}
    except (OSError, http.client.HTTPException, ValueError, etree.LxmlError):
        return result


def _timeout(*_):
    raise TimeoutError


if __name__ == "__main__":
    signal.signal(signal.SIGALRM, _timeout)
    signal.alarm(12)
    print(json.dumps(lookup(sys.argv[1] if len(sys.argv) == 2 else ""), ensure_ascii=False))
