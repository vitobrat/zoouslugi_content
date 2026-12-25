"""Check offline authoring and render its source with the worker's exporter."""

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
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
        command = """
set -eu
test ! -e /run/secrets
test ! -e /home/studio/.pi/agent
test ! -e /home/studio/.codex
test ! -e /app/node_modules
test ! -e /app/.runtime/browser
for tool in ffmpeg ffprobe chromium chrome curl; do ! command -v "$tool" || exit 1; done
for pkg in animejs gsap three lottie-web; do test ! -e "/opt/hf/node_modules/$pkg"; done
node --version
npm --version
hyperframes --version
mkdir "$PI_WORK_DIR/source"
cd "$PI_WORK_DIR/source"
python -c 'import socket; assert {name for _, name in socket.if_nameindex()} <= {"lo"}'
cat > index.html <<'HTML'
<!doctype html>
<html><head><meta charset="utf-8"><style>
body { margin:0; } #main { width:640px; height:360px; background:#264438; color:white; }
h1 { margin:0; padding:60px; font: bold 48px sans-serif; }
</style></head><body><main id="main" data-composition-id="main" data-no-timeline data-start="0" data-duration="1" data-width="640" data-height="360">
<h1 id="title" class="clip" data-start="0" data-duration="1" data-track-index="0">Studio</h1></main></body></html>
HTML
hyperframes lint .
"""
        subprocess.run(
            ["/app/.venv/bin/python", "-I", "/app/pi_runtime/local_shell.py", command],
            check=True, env={**os.environ, "PI_STUDIO_IMAGE_DIR": str(work / "images")},
        )
        subprocess.run([sys.executable, "-m", "pi_runtime.snapshots", str(src), str(work / "png"), "0.5"], check=True)
        subprocess.run([sys.executable, "-m", "pi_runtime.video", str(src), str(work / "render.mp4")], check=True)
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
