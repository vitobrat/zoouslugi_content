"""Store original uploads and publish the files produced by one author."""

import hashlib
import re
import shutil
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO
from uuid import UUID, uuid4
from zipfile import ZipFile

from creation.domain.value_objects import MAX_INPUT_BYTES, RESULT_SUFFIXES, Attachment, is_safe_filename
from pi_runtime.video import verify_video

class Workspace:
    """Keep inputs, editable source and downloadable outputs in separate directories."""

    def __init__(self, store: Path):
        self.store = store.resolve()

    @contextmanager
    def stage(self, files: Sequence[tuple[str, BinaryIO]]) -> Iterator[tuple[tuple[Attachment, ...], Path]]:
        """Spool uploads before admission; identical names never overwrite one another."""
        with tempfile.TemporaryDirectory(dir=self.store, prefix=".upload-") as directory:
            stage = Path(directory) / "inputs"
            stage.mkdir(mode=0o700)
            items = []
            total = 0
            for index, (raw, file) in enumerate(files, 1):
                name = (raw or "").replace("\\", "/").rsplit("/", 1)[-1]
                suffix = Path(name).suffix.lower()
                stored = f"{index:02}" + (suffix if re.fullmatch(r"\.[a-z0-9]{1,12}", suffix) else ".bin")
                digest, size = hashlib.sha256(), 0
                with (stage / stored).open("xb") as dest:
                    while chunk := file.read(1024 * 1024):
                        total += len(chunk)
                        size += len(chunk)
                        if total > MAX_INPUT_BYTES:
                            raise OverflowError("Суммарный размер вложений больше 32 МиБ.")
                        dest.write(chunk)
                        digest.update(chunk)
                items.append(Attachment(name=name, stored=stored, size=size, sha256=digest.hexdigest()))
            yield tuple(items), stage

    def path(self, key: UUID) -> Path:
        """Derive a stable workspace path from the request identity."""
        return self.store / str(UUID(str(key)))

    def prepare(self, key: UUID, stage: Path | None) -> None:
        """Prepare storage for an identity proven absent under the admission lock."""
        work = self.path(key)
        if work.exists() or work.is_symlink():
            # A crash can leave bytes between mkdir and the first DB commit.
            # Preserve them for diagnosis; never reuse them as the new inputs.
            work.rename(self.store / f".uncommitted-{key}-{uuid4().hex}")
        work.mkdir(mode=0o700)
        try:
            (work / "output").mkdir(mode=0o700)
            if stage is not None:
                stage.rename(work / "inputs")
        except BaseException:
            self.discard(key)
            raise

    def discard(self, key: UUID) -> None:
        """Roll back an uncommitted workspace."""
        shutil.rmtree(self.path(key), ignore_errors=True)

    def artifact(self, key: UUID, name: str) -> Path:
        """Resolve a single regular, nonlinked output, never a path from model text."""
        path = self.path(key) / "output" / name
        if (not is_safe_filename(name) or name.startswith(".") or path.suffix.lower() not in RESULT_SUFFIXES
                or path != path.resolve() or not path.is_file() or path.stat().st_nlink != 1):
            raise FileNotFoundError("Файл не найден.")
        return path

    def collect(self, key: UUID) -> tuple[str, ...]:
        """Validate media and package only the finished, downloadable files."""
        output = self.path(key) / "output"
        if output != output.resolve():
            raise ValueError("Каталог результата был перемещён.")
        names = []
        for item in sorted(output.iterdir()):
            try:
                file = self.artifact(key, item.name)
            except FileNotFoundError:
                continue
            if not file.stat().st_size:
                continue
            if file.suffix.lower() == ".mp4":
                try:
                    verify_video(file)
                except (KeyError, ValueError) as error:
                    raise ValueError(f"Файл {file.name} не прошёл проверку MP4/H.264.") from error
            names.append(file.name)
        if names and not any(name.lower().endswith(".zip") for name in names):
            with ZipFile(output / "Материалы.zip", "x", allowZip64=True) as archive:
                for name in names:
                    archive.write(output / name, name)
            names.append("Материалы.zip")
        return tuple(names)

    def caption(self, key: UUID, names: Sequence[str]) -> str | None:
        """Return the published caption for inline display."""
        if "Подпись.txt" in names:
            try:
                file = self.artifact(key, "Подпись.txt")
                if file.stat().st_size <= 128000:
                    return file.read_text(encoding="utf-8-sig", errors="replace")
            except FileNotFoundError:
                pass
        return None
