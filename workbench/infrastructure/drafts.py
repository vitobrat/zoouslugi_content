"""Private failed-attempt snapshots. Only an explicit retry can restore one."""

import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path
from uuid import UUID

from PIL import Image

from workbench.infrastructure.pi_archive import (
    MAX_ARCHIVE, MAX_FILE, MAX_JSON, MAX_TREE, digest, inventory, pack, regular, unpack,
)


def binding(job: dict) -> str:
    """Include the selected base version, author, branch and frozen inputs."""
    data = {k: v for k, v in job.items() if k not in {"id", "retry_attempt_id", "retry_parent", "retry_diagnostic"}}
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def save(root: Path, stage: Path, receipt: dict) -> bool:
    """Seal a stopped workspace atomically, including images made before HTML exists."""
    if not receipt.get("draft_binding"):
        return False
    parent = receipt.get("retry_parent")
    drafts = root / "drafts"
    if receipt["phase"] == "restore" and (not parent or not (drafts / str(UUID(parent))).is_dir()):
        return False
    work = stage / "work"
    if work.resolve() != work or not work.is_dir():
        return False
    drafts.mkdir(mode=0o700, exist_ok=True)
    target = drafts / str(UUID(receipt["id"]))
    if target.exists():
        return True
    with tempfile.TemporaryDirectory(dir=drafts) as raw:
        folder = Path(raw)
        if receipt["phase"] == "restore":
            # No author ran. Retain the previous draft, never the partial workspace.
            link = {"job": receipt["id"], "binding": receipt["draft_binding"], "restore_parent": parent}
            (folder / "manifest.json").write_text(json.dumps(link))
            folder.rename(target)
            return True
        files = {}
        total = 0
        for images in (stage / "generated", work / "images"):
            if not images.is_dir() or images.resolve() != images:
                continue
            for path in images.glob("pi-image-*.png"):
                if path.name in files or len(files) >= 128 or not re.fullmatch(r"pi-image-[a-f0-9-]{36}\.png", path.name):
                    continue
                try:
                    size = regular(path, MAX_FILE)
                    if total + size > MAX_TREE:
                        continue
                    with Image.open(path, formats=["PNG"]) as image:
                        image.verify()
                except (ValueError, SyntaxError, OSError, Image.DecompressionBombError):
                    continue
                shutil.copyfile(path, folder / path.name)
                files[path.name] = digest(folder / path.name)
                total += size
        try:
            hashes = inventory(work / "source")
        except (ValueError, OSError):
            hashes = None
        if hashes:
            pack(work / "source", hashes, {}, folder / "source.zip")
            files["source.zip"] = digest(folder / "source.zip")
        if not files:
            return False
        for path in (work / "result.json", stage / "images.jsonl", stage / "confirmed.json"):
            try:
                regular(path, MAX_JSON)
            except (ValueError, OSError):
                continue
            shutil.copyfile(path, folder / path.name)
            files[path.name] = digest(folder / path.name)
        manifest = {"binding": receipt["draft_binding"], "files": files, "job": receipt["id"],
                    "session": receipt.get("session_id"), "phase": receipt["phase"],
                    "export_only": receipt.get("export_only", False)}
        (folder / "manifest.json").write_text(json.dumps(manifest))
        folder.rename(target)
    return True


def restore(root: Path, stage: Path, job: dict) -> dict | None:
    """Verify provenance and bytes before making a copy visible to Pi."""
    if job.get("retry_attempt_id") != job["id"] or not job.get("retry_parent"):
        return None
    folder = root / "drafts" / str(UUID(job["retry_parent"]))
    if not folder.exists():
        return None
    expected_binding = binding(job)
    seen = {job["id"]}
    while True:
        if folder.name in seen:
            raise ValueError("Нарушена цепочка восстановления черновика.")
        seen.add(folder.name)
        regular(folder / "manifest.json", MAX_JSON)
        manifest = json.loads((folder / "manifest.json").read_bytes())
        if manifest["job"] != folder.name or manifest["binding"] != expected_binding:
            raise ValueError("Черновик относится к другой версии работы.")
        if "restore_parent" not in manifest:
            break
        folder = root / "drafts" / str(UUID(manifest["restore_parent"]))
    work = stage / "work"
    for name, expected in manifest["files"].items():
        if (name not in {"source.zip", "result.json", "images.jsonl", "confirmed.json"}
                and not re.fullmatch(r"pi-image-[a-f0-9-]{36}\.png", name)):
            raise ValueError("Некорректный файл черновика.")
        path = folder / name
        regular(path, MAX_ARCHIVE)
        if digest(path) != expected:
            raise ValueError("Нарушена целостность сохранённого черновика.")
        if name == "source.zip":
            unpack(path, stage / "draft")
            shutil.rmtree(work / "source")
            (stage / "draft/source").rename(work / "source")
        elif name == "result.json":
            shutil.copyfile(path, work / name)
        elif name in {"images.jsonl", "confirmed.json"}:
            shutil.copyfile(path, stage / name)
        else:
            (work / "images").mkdir(exist_ok=True)
            shutil.copyfile(path, work / "images" / name)
            (stage / "generated").mkdir(exist_ok=True)
            shutil.copyfile(path, stage / "generated" / name)
    supplement = root / "recovered-images" / folder.name
    if supplement.exists():
        _restore_image(folder, supplement, stage, manifest)
    return manifest


def _restore_image(folder: Path, supplement: Path, stage: Path, manifest: dict) -> None:
    """Apply a privately verified late PNG to a retry copy, never to the sealed draft."""
    regular(supplement / "receipt.json", MAX_JSON)
    receipt = json.loads((supplement / "receipt.json").read_bytes())
    if (receipt["manifest_sha256"] != digest(folder / "manifest.json")
            or receipt["job"] != manifest["job"] or receipt["session"] != manifest["session"]
            or "images.jsonl" not in manifest["files"] or manifest["export_only"]):
        raise ValueError("Иллюстрация относится к другому черновику.")
    entry = {k: receipt[k] for k in ("name", "digest", "request", "thread")}
    name = entry["name"]
    if (not re.fullmatch(r"pi-image-[a-f0-9-]{36}\.png", name) or name in manifest["files"]
            or not re.fullmatch(r"[a-f0-9]{64}", entry["request"]) or str(UUID(entry["thread"])) != entry["thread"]):
        raise ValueError("Некорректная квитанция иллюстрации.")
    journal = stage / "images.jsonl"
    for existing in map(json.loads, journal.read_text().splitlines()):
        if existing["thread"] == entry["thread"] or existing["request"] == entry["request"]:
            raise ValueError("Иллюстрация уже учтена в черновике.")
    source = supplement / name
    regular(source, MAX_FILE)
    if digest(source) != entry["digest"]:
        raise ValueError("Нарушена целостность восстановленной иллюстрации.")
    with Image.open(source, formats=["PNG"]) as image:
        image.verify()
    for target in (stage / "generated", stage / "work/images"):
        target.mkdir(exist_ok=True)
        shutil.copyfile(source, target / name)
    with journal.open("a") as stream:
        stream.write(json.dumps(entry) + "\n")
    manifest["files"][name] = entry["digest"]
    manifest["files"]["images.jsonl"] = digest(journal)
    manifest["recovered_image"] = name
