"""Export an authored HyperFrames project to numbered PNGs at explicit times."""

import argparse
import hashlib
import json
import shutil
import tempfile
from pathlib import Path

from pi_runtime.sandbox import controlled_process, sandbox_command
from pi_runtime.render_error import describe


def check(source: Path, times: list[float]) -> dict:
    """Run the exact browser check used by export, without producing PNGs."""
    return _process(source, None, times)


def export(source: Path, output: Path, times: list[float]) -> None:
    """Export a checked carousel."""
    _process(source, output, times)


def _process(source: Path, output: Path | None, times: list[float]) -> dict:
    """Retry only a failed Chromium shutdown, once in a new namespace."""
    try:
        return _attempt(source, output, times)
    except ValueError as exc:
        if "Browser process did not exit after forced shutdown." not in str(exc):
            raise
    return _attempt(source, output, times)


def _attempt(source: Path, output: Path | None, times: list[float]) -> dict:
    """Run the studio renderer against a disposable copy of the source."""
    digest = hashlib.sha256((source / "index.html").read_bytes()).hexdigest()
    if output is not None:
        output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pi-snapshot-") as directory:
        work = Path(directory)
        shutil.copytree(source, work / "source", ignore=shutil.ignore_patterns(".hyperframes", "node_modules"))
        for operation in ("check", "snapshot"):
            request = {
                "version": 1, "source_digest": digest, "format": "carousel",
                "operation": operation, "parameters": {"times": times},
                "slots": [{"time": value, "name": f"{i:02}.png"} for i, value in enumerate(times, 1)],
            }
            (work / "request.json").write_text(json.dumps(request))
            controlled_process(sandbox_command(work, ["/node", "/app/renderer/native.mjs"]), timeout=180)
            result = json.loads((work / "result.json").read_text())
            if not result["ok"]:
                raise ValueError(describe(operation, result))
            if output is None:
                return result["report"]
        for index, timestamp in enumerate(times, 1):
            name = f"{timestamp:.3f}".rstrip("0").rstrip(".")
            shutil.copyfile(work / "artifacts/frames" / f"at-{name}s.png", output / f"{index:02}.png")
        return {}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("times", type=float, nargs="+")
    args = parser.parse_args()
    export(args.source, args.output, args.times)
