"""Verify an offline or quiescent restore by reading every referenced asset."""

import hashlib
import json
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from workbench.domain.model import descriptor, filename
from workbench.infrastructure.objects import from_env
from workbench.migrate import store_path


def audit(store: Path, objects) -> dict:
    """Return a deterministic comparison digest without exposing keys or user content."""
    manifest = []
    legacy = []
    with closing(sqlite3.connect((store / "requests.sqlite").resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        for key, raw in db.execute("SELECT id,attachments FROM wb_generations ORDER BY id"):
            manifest.extend((key, descriptor(entry)) for entry in json.loads(raw))
        for key, raw in db.execute("SELECT id,result FROM wb_versions ORDER BY id"):
            version = json.loads(raw)
            manifest.extend((key, descriptor(entry)) for entry in [version["source"], *version["files"]])
        for key, raw in db.execute("SELECT id,files FROM content_requests ORDER BY id"):
            legacy.extend((key, filename(name)) for name in json.loads(raw))
    digest = hashlib.sha256()
    total = 0
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "asset"
        for key, item in manifest:
            objects.fetch(item, path)
            digest.update(json.dumps([key, item], sort_keys=True).encode() + b"\n")
            total += item["size"]
            path.unlink()
    for key, name in legacy:
        path = store / key / "output" / name
        if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError("Недоступен файл старого архива.")
        with path.open("rb") as stream:
            sha = hashlib.file_digest(stream, "sha256").hexdigest()
        digest.update(json.dumps([key, name, sha]).encode() + b"\n")
        total += path.stat().st_size
    return {"object_refs": len(manifest), "legacy_files": len(legacy), "bytes": total,
            "manifest_sha256": digest.hexdigest()}


if __name__ == "__main__":
    print(json.dumps(audit(store_path().resolve(), from_env()), sort_keys=True))
