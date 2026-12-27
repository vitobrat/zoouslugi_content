"""Serialize optional public inspections and share page evidence within a brief."""

import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit


if __package__:
    from .public_web import offline_only
else:  # Pi runs this script with python -I.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from public_web import offline_only

ROOT = Path(__file__).resolve().parents[1]


def _key(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _save(path: Path, payload: dict) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as stream:
        json.dump(payload, stream, ensure_ascii=False)
    os.replace(stream.name, path)


def _open(url: str) -> dict:
    """Run one disposable reader, without Pi credentials, cookies or workspace."""
    try:
        result = subprocess.run(
            [shutil.which("node") or "node", str(ROOT / "pi_runtime/reference_browser.mjs"), url],
            cwd=ROOT, timeout=40, capture_output=True, check=True,
            env={"PATH": os.environ["PATH"], "HOME": "/tmp", "LANG": "C.UTF-8"},
        )
        if len(result.stdout) <= 6 * 1024 * 1024:
            return json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return {"error": "Браузер не завершил просмотр.", "browser": {"outcome": "unavailable"}}


def inspect(url: str, group: Path) -> dict:
    """Coalesce concurrent opens and stop on a site challenge across all slots."""
    addr = urlsplit(url)
    host = addr.hostname or ""
    if (offline_only(url) or addr.scheme != "https" or not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,63}", host)
            or addr.netloc != host or re.search(r"[\s\\]", url) or len(url) > 2048):
        raise ValueError("Нужна публичная страница.")
    query = [(k, v) for k, v in parse_qsl(addr.query, keep_blank_values=True)
             if not re.match(r"^(utm_|fbclid$|gclid$|yclid$)", k, re.I)]
    key = addr._replace(query=urlencode(query), fragment="").geturl()
    if host in {"instagram.com", "www.instagram.com"}:
        match = re.fullmatch(r"/(?:reel|p)/([\w-]{1,32})/?", addr.path, re.ASCII)
        if not match or addr.query:
            raise ValueError("Нужна ссылка на пост.")
        key = "instagram:" + match[1]
    cache = group / "browser"
    cache.mkdir(exist_ok=True, mode=0o700)
    entry = cache / _key(key)
    pause = group.parent / ("pause-" + _key(host.removeprefix("www.")))
    deadline = time.monotonic() + 42
    with (group.parent / "browser.lock").open("a") as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    return {"error": "Браузер занят. Продолжи по превью.",
                            "browser": {"outcome": "busy", "opened": False}}
                time.sleep(0.15)
        now = time.time()
        if entry.exists() and now - entry.stat().st_mtime < 1800:
            saved = json.loads(entry.read_bytes())
            saved["browser"].update(cached=True, opened=False)
            if "source" in saved:
                saved["source"] = url
            return saved
        if pause.exists() and now - pause.stat().st_mtime < 900:
            return {"error": "Площадка временно ограничила доступ. Не повторяй просмотр.",
                    "browser": {"outcome": "paused", "opened": False}}
        if deadline - time.monotonic() < 20:
            return {"error": "Браузер занят. Продолжи по превью.",
                    "browser": {"outcome": "busy", "opened": False}}
        data = _open(url)
        info = data["browser"]
        info["cached"] = False
        if info["outcome"] == "blocked":
            pause.touch(mode=0o600)
        else:
            _save(entry, data)
        return data


if __name__ == "__main__":
    try:
        print(json.dumps(inspect(sys.argv[1], Path(os.environ["PI_IDEA_REFERENCE_GROUP"])), ensure_ascii=False))
    except (KeyError, OSError, ValueError):
        print(json.dumps({"error": "Браузерный просмотр недоступен.", "browser": {"outcome": "unavailable"}}))
