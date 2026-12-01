"""Render the packaged CLI template through the same nested sandbox as Pi."""

import os
import argparse
import hashlib
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path("/app")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", type=Path, help="Copy verified artifacts into a new directory.")
    save = parser.parse_args().save
    with tempfile.TemporaryDirectory(dir=ROOT / "data", prefix="render-check-") as name:
        work = Path(name)
        src = work / "source"
        src.mkdir()
        template = ROOT / "node_modules/hyperframes/dist/templates/blank/index.html"
        html = template.read_text().replace(
            "https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js", "gsap.min.js"
        ).replace("1920", "640").replace("1080", "360").replace('duration="10"', 'duration="1"')
        (src / "index.html").write_text(html)
        shutil.copyfile(ROOT / "node_modules/gsap/dist/gsap.min.js", src / "gsap.min.js")
        command = """
set -eu
test ! -e /run/secrets
test ! -e /home/studio/.pi/agent
test ! -e /home/studio/.codex
python -m pi_runtime.snapshots "$PI_WORK_DIR/source" "$PI_WORK_DIR/png" 0.5
python -m pi_runtime.video "$PI_WORK_DIR/source" "$PI_WORK_DIR/render.mp4"
"""
        subprocess.run(
            ["/app/.venv/bin/python", "-I", "/app/pi_runtime/local_shell.py", command],
            check=True, env={**os.environ, "PI_STUDIO_IMAGE_DIR": str(work / "images")},
        )
        with Image.open(work / "png/01.png") as png:
            assert png.format == "PNG" and png.size == (640, 360)
            assert png.convert("L").getextrema()[0] != png.convert("L").getextrema()[1]
        for path in (work / "png/01.png", work / "render.mp4"):
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            print(f"{path.name}: {path.stat().st_size} bytes sha256={digest}")
        if save is not None:
            save.mkdir(mode=0o700, exist_ok=False)
            shutil.copyfile(work / "png/01.png", save / "01.png")
            shutil.copyfile(work / "render.mp4", save / "render.mp4")
            shutil.copytree(src, save / "source")


if __name__ == "__main__":
    main()
