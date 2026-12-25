"""Check a local HyperFrames composition and export a browser-ready MP4."""

import argparse
import hashlib
import json
import shutil
import tempfile
from pathlib import Path

from pi_runtime.sandbox import controlled_process, sandbox_command
from pi_runtime.render_error import describe


def _inspect(path: Path, args: list[str], timeout: int) -> bytes:
    """Run a bounded read-only media check in the renderer sandbox."""
    with tempfile.TemporaryDirectory(prefix="pi-probe-") as directory:
        command = sandbox_command(Path(directory), args)
        split = command.index("--")
        command[split:split] = ["--ro-bind", str(path.resolve(strict=True)), "/input.mp4"]
        return controlled_process(command, timeout=timeout).stdout


def verify_video(path: Path) -> None:
    """Require a timed H.264 MP4 with decodable video and audio packets."""
    report = json.loads(_inspect(path, [
        "/app/node_modules/@ffprobe-installer/linux-x64/ffprobe", "-v", "error",
        "-show_entries", "format=format_name,duration:stream=codec_type,codec_name,width,height",
        "-of", "json", "/input.mp4",
    ], timeout=30))
    if not ("mp4" in report["format"]["format_name"].split(",") and float(report["format"].get("duration", 0)) > 0
            and any(s["codec_type"] == "video" and s["codec_name"] == "h264" and s.get("width") and s.get("height")
                    for s in report["streams"])):
        raise ValueError("Нужен воспроизводимый MP4 с видеодорожкой H.264.")
    # Fast-start headers can survive a truncated final packet.
    _inspect(path, [
        "/app/node_modules/@ffmpeg-installer/linux-x64/ffmpeg", "-v", "error", "-xerror",
        "-abort_on", "empty_output", "-i", "/input.mp4", "-map", "0:v", "-map", "0:a?", "-f", "null", "-",
    ], timeout=90)


def _process(source: Path, destination: Path | None) -> None:
    if destination is not None and destination.suffix.lower() != ".mp4":
        raise ValueError("Укажите имя выходного файла с расширением .mp4.")
    digest = hashlib.sha256((source / "index.html").read_bytes()).hexdigest()
    scratch = None
    if destination is not None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not destination.parent.resolve().is_relative_to(source.resolve()):
            scratch = destination.parent
    with tempfile.TemporaryDirectory(prefix="pi-video-", dir=scratch) as directory:
        work = Path(directory)
        shutil.copytree(source, work / "source", ignore=shutil.ignore_patterns(".hyperframes", "node_modules"))
        operations = (("check", 170),) if destination is None else (("check", 170), ("render", 620))
        for operation, timeout in operations:
            (work / "request.json").write_text(json.dumps({
                "version": 1, "source_digest": digest, "format": "video", "operation": operation,
            }))
            controlled_process(sandbox_command(work, ["/node", "/app/renderer/native.mjs"]), timeout=timeout)
            result = json.loads((work / "result.json").read_text())
            if not result["ok"]:
                raise ValueError(describe(operation, result))
        if destination is None:
            return
        encoded = work / "artifacts/video.mp4"
        verify_video(encoded)
        with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as handle:
            temp = Path(handle.name)
        try:
            shutil.copyfile(encoded, temp)
            temp.replace(destination)
        finally:
            temp.unlink(missing_ok=True)


def render(source: Path, destination: Path) -> None:
    """Publish the video only after both native check and render succeed."""
    _process(source, destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", nargs="?", type=Path)
    parser.add_argument("--check-only", action="store_true", help="Run the same video checks without encoding.")
    args = parser.parse_args()
    if args.check_only == (args.destination is not None):
        parser.error("Provide either an output file or --check-only.")
    _process(args.source, args.destination)
