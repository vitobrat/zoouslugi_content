"""Verify declared browser assets are available inside a portable source tree."""

import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit


_CSS = re.compile(r"""url\(\s*["']?([^)"']+)["']?\s*\)|@import\s+["']([^"']+)["']""", re.I)


def _css_refs(css: str) -> list[str]:
    return [match[1] or match[2] for match in _CSS.finditer(css)]


_CANDIDATE = re.compile(r"[^,\t\n\f\r ][^\t\n\f\r ]*")
_DESCRIPTOR = re.compile(r"(?:[1-9][0-9]*w|(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)x)")


def _srcset_refs(value: str) -> list[str]:
    """Read candidate URLs with optional width or density descriptors."""
    refs = []
    pos = 0
    while candidate := _CANDIDATE.search(value, pos):
        url = candidate[0]
        if url.lower().startswith("data:"):
            raise ValueError("Для srcset сохраните изображение отдельным файлом вместо data URI.")
        refs.append(url.rstrip(","))
        pos = candidate.end()
        if not url.endswith(","):
            end = value.find(",", pos)
            descriptor = value[pos:end if end >= 0 else len(value)].strip(" \t\n\f\r")
            if descriptor and not _DESCRIPTOR.fullmatch(descriptor):
                raise ValueError("Недопустимый дескриптор изображения в srcset.")
            if end < 0:
                break
            pos = end + 1
    return refs


class _Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.refs = []
        self.style = False

    def handle_starttag(self, tag, attrs):
        self.style = tag == "style"
        for key, value in attrs:
            if not value:
                continue
            if key in {"src", "poster", "data-composition-src"} or (
                    key in {"href", "xlink:href"} and tag in {"link", "image", "use", "script", "feimage"}):
                self.refs.append(value)
            if key == "style":
                self.refs.extend(_css_refs(value))
            if key == "srcset" and tag in {"img", "source"}:
                self.refs.extend(_srcset_refs(value))
            if tag == "base" and key == "href":
                raise ValueError("Используйте пути к ресурсам относительно исходника, без base href.")

    def handle_data(self, data):
        if self.style:
            self.refs.extend(_css_refs(data))

    def handle_endtag(self, tag):
        if tag == "style":
            self.style = False


def validate_dependencies(root: Path) -> None:
    """Resolve static HTML, SVG and stylesheet dependencies from the entry page."""
    visited = set()
    pending = [root / "index.html"]
    while pending:
        path = pending.pop()
        if path in visited:
            continue
        visited.add(path)
        ext = path.suffix.lower()
        if ext not in {".html", ".htm", ".svg", ".css"}:
            continue
        if path.stat().st_size > 16 * 1024 * 1024:
            raise ValueError("Слишком большой текстовый файл композиции.")
        data = path.read_text(encoding="utf-8-sig")
        if ext == ".css":
            refs = _css_refs(data)
        else:
            page = _Page()
            page.feed(data)
            page.close()
            refs = page.refs
        for ref in refs:
            ref = ref.strip()
            if not ref or ref.startswith("#") or ref.lower().startswith("data:"):
                continue
            url = urlsplit(ref)
            decoded = unquote(url.path)
            target = (path.parent / decoded).resolve()
            if (url.scheme or url.netloc or decoded.startswith(("/", "\\")) or "\\" in decoded
                    or not target.is_relative_to(root) or not target.is_file()):
                raise ValueError(f"В исходнике {path.relative_to(root)} не сохранён локальный ресурс.")
            pending.append(target)
