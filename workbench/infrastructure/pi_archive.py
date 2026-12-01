"""Freeze and restore portable, bounded HyperFrames projects."""

import hashlib
import json
import os
import shutil
import stat
import struct
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile, ZipInfo

MIB = 1024 * 1024
MAX_TREE = 256 * MIB
MAX_FILE = 128 * MIB
MAX_ENTRIES = 2048
MAX_ARCHIVE = MAX_TREE + 4 * MIB
MAX_JSON = 192 * 1024
MAX_METADATA = 512 * 1024


def regular(path: Path, limit: int) -> int:
    """Require a bounded regular file with no path or hard links."""
    st = path.lstat()
    if (path.resolve() != path or not stat.S_ISREG(st.st_mode)
            or st.st_nlink != 1 or st.st_size > limit):
        raise ValueError("Недопустимый тип, ссылка или размер файла.")
    return st.st_size


def digest(path: Path) -> str:
    """Hash a local artifact without loading it into memory."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _parts(name: str) -> tuple[str, ...]:
    parts = PurePosixPath(name).parts
    if (not parts or len(parts) > 24 or "/".join(parts) != name or len(name.encode()) > 1024
            or any(not part or part.startswith(".") or part == "node_modules" or ":" in part
                   or "\\" in part or "/" in part or not part.isprintable()
                   or len(part.encode()) > 255 for part in parts)):
        raise ValueError(f"Недопустимый путь в архиве исходников: {ascii(name)[:160]}.")
    if parts != ("export.json",) and not (parts[0] == "source" and len(parts) > 1):
        raise ValueError("Неизвестный элемент архива исходников.")
    return parts


def inventory(source: Path) -> dict[str, str]:
    """Verify all source dependencies and return their ordered hashes."""
    if source.resolve() != source or not source.is_dir():
        raise ValueError("Не найдена папка исходников.")
    total = entries = 0
    hashes = {}
    pending = [source]
    while pending:
        with os.scandir(pending.pop()) as items:
            for entry in items:
                # HyperFrames can create local check reports during the author's preview.
                # These are disposable build inputs, not editable project resources.
                if entry.name in {".hyperframes", "node_modules", ".git", ".gitignore", ".DS_Store"}:
                    continue
                path = Path(entry.path)
                name = path.relative_to(source.parent).as_posix()
                _parts(name)
                entries += 1
                if entries >= MAX_ENTRIES:
                    raise ValueError("Слишком много файлов в исходнике.")
                if entry.is_dir(follow_symlinks=False):
                    pending.append(path)
                    continue
                total += regular(path, MAX_FILE)
                if total > MAX_TREE - MAX_METADATA:
                    raise ValueError("Исходник превышает 256 МиБ.")
                hashes[name] = digest(path)
    if "source/index.html" not in hashes or not (source / "index.html").stat().st_size:
        raise ValueError("Не создан редактируемый source/index.html.")
    return dict(sorted(hashes.items()))


def pack(source: Path, hashes: dict, metadata: dict, destination: Path) -> None:
    """Archive the validated source, its original assets and export settings."""
    with ZipFile(destination, "x", allowZip64=False) as archive:
        archive.writestr("export.json", json.dumps(metadata, ensure_ascii=False))
        for name in hashes:
            with (source.parent / name).open("rb") as stream, archive.open(ZipInfo(name), "w") as target:
                shutil.copyfileobj(stream, target, MIB)


def unpack(artifact: Path, destination: Path) -> dict:
    """Extract into a new empty directory after validating all members."""
    regular(artifact, MAX_ARCHIVE)
    if destination.exists():
        raise ValueError("Для восстановления нужен новый каталог.")
    destination.mkdir(mode=0o700)
    try:
        # Bound central-directory allocation before ZipFile builds its member table.
        with artifact.open("rb") as stream:
            stream.seek(-22, os.SEEK_END)
            magic, disk, start, here, total, size, offset, comment = struct.unpack(
                "<4s4H2LH", stream.read(22)
            )
            if (magic != b"PK\x05\x06" or disk or start or comment or total != here
                    or total > MAX_ENTRIES or size > 4 * MIB
                    or offset + size != stream.tell() - 22):
                raise ValueError("Недопустимый каталог ZIP или превышен лимит исходников.")
        with ZipFile(artifact) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_ENTRIES or sum(e.file_size for e in entries) > MAX_TREE:
                raise ValueError("Архив исходников слишком большой.")
            seen = set()
            for item in entries:
                _parts(item.filename)
                mode = stat.S_IFMT(item.external_attr >> 16)
                if (item.orig_filename != item.filename or item.filename in seen or item.flag_bits & 1
                        or mode not in (0, stat.S_IFREG) or item.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                        or item.file_size > (MAX_METADATA if item.filename == "export.json" else MAX_FILE)):
                    raise ValueError("Недопустимый элемент архива исходников.")
                seen.add(item.filename)
            if not {"source/index.html", "export.json"} <= seen:
                raise ValueError("Архив исходников неполон.")
            for item in entries:
                path = destination / item.filename
                path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with archive.open(item) as stream, path.open("xb") as target:
                    shutil.copyfileobj(stream, target, MIB)
                if path.stat().st_size != item.file_size:
                    raise ValueError("Неполный файл в архиве исходников.")
        return json.loads((destination / "export.json").read_text(encoding="utf-8"))
    except (OSError, BadZipFile, UnicodeError) as error:
        raise ValueError("Не удалось восстановить исходник версии.") from error
