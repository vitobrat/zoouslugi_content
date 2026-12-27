"""Read public pages and search public indexes without an agent or API key."""

import ipaddress
import json
import re
import socket
import subprocess
import sys
import unicodedata
from html.parser import HTMLParser
from urllib.parse import parse_qs, unquote, urlencode, urljoin, urlsplit
from xml.etree import ElementTree


def offline_only(url: str) -> bool:
    """Keep the owner site and remote readers out of direct and nested URLs."""
    for _ in range(5):
        value = unicodedata.normalize("NFKC", url).lower().replace("。", ".")
        value = re.sub(r"[\s\x00-\x1f\u00ad\u200b-\u200d\ufeff]", "", value)
        if "zoouslugi.com" in value or "jina.ai" in value:
            return True
        decoded = unquote(value)
        if decoded == value:
            return False
        url = decoded
    return True


def fetch(url: str) -> str:
    """Fetch a public URL and check every redirect before following it."""
    for _ in range(6):
        parts = urlsplit(url)
        if parts.scheme not in {"https", "http"} or not parts.hostname or parts.username is not None:
            raise ValueError("Нужен публичный HTTP(S) URL.")
        host = parts.hostname.encode("idna").decode().lower()
        if offline_only(host.rstrip(".")) or offline_only(url) or re.search(r"[%\\\s]", host):
            raise ValueError("Этот адрес доступен только в локальных материалах.")
        port = parts.port or (443 if parts.scheme == "https" else 80)
        ips = [ipaddress.ip_address(a[4][0]) for a in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
        if not ips or not all(ip.is_global and not ip.is_multicast for ip in ips):
            raise ValueError("Доступны только публичные адреса.")
        ip = next((ip for ip in ips if ip.version == 4), ips[0])
        target = str(ip) if ip.version == 4 else f"[{ip}]"
        result = subprocess.run([
            "/usr/bin/curl", "-q", "--silent", "--show-error", "--globoff", "--noproxy", "*",
            "--proto", "=https,http", "--max-time", "12", "--max-filesize", "2097152",
            "--resolve", f"{host}:{port}:{target}", "--user-agent", "Mozilla/5.0",
            "--write-out", "\n%{http_code}\t%{redirect_url}", "--", url,
        ], capture_output=True, timeout=14, check=True)
        body, trailer = result.stdout.rsplit(b"\n", 1)
        status, redirect = trailer.decode().split("\t", 1)
        if status.startswith("3") and redirect:
            url = urljoin(url, redirect)
            continue
        if status.startswith("2"):
            return body.decode("utf-8", "replace")
        raise ValueError(f"Сайт ответил HTTP {status}.")
    raise ValueError("Слишком много перенаправлений.")


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.results = []
        self.current = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a" and "result-link" in (a.get("class") or "").split():
            href = a.get("href") or ""
            if urlsplit(href).hostname in {"duckduckgo.com", "lite.duckduckgo.com"}:
                href = parse_qs(urlsplit(href).query).get("uddg", [""])[0]
            if href.startswith(("https://", "http://")) and not offline_only(href):
                self.current = {"title": "", "url": href}

    def handle_data(self, data):
        if self.current is not None:
            self.current["title"] += data

    def handle_endtag(self, tag):
        if tag == "a" and self.current is not None:
            self.results.append(self.current)
            self.current = None


def search(query: str) -> dict:
    """Return actual result links, including the index used."""
    q = urlencode({"q": query})
    try:
        parser = Links()
        parser.feed(fetch("https://lite.duckduckgo.com/lite/?" + q))
        if parser.results:
            return {"source": "DuckDuckGo", "results": parser.results[:10]}
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    rss = ElementTree.fromstring(fetch("https://www.bing.com/search?format=rss&" + q))
    if rss.tag != "rss":
        raise ValueError("Поисковики не вернули доступную выдачу.")
    results = [{"title": item.findtext("title"), "url": link}
               for item in rss.findall("./channel/item") if (link := item.findtext("link")) and not offline_only(link)]
    return {"source": "Bing", "results": results[:10]}


if __name__ == "__main__":
    try:
        action, value = sys.argv[1:]
        if action == "search":
            print(json.dumps(search(value), ensure_ascii=False))
        elif action == "fetch":
            print(fetch(value)[:64000])
        else:
            raise ValueError("Неизвестный инструмент.")
    except Exception as error:
        sys.exit(f"Интернет-запрос не выполнен: {type(error).__name__}: {str(error)[:240]}")
