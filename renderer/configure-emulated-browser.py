"""Extend only Chromium process deadlines in the pinned CLI for emulated servers."""

import hashlib
import sys
from pathlib import Path


def configure(mode: str) -> None:
    """Keep upstream timings unless the image explicitly targets software emulation."""
    if mode == "standard":
        return
    if mode != "emulated":
        raise ValueError("Expected standard or emulated browser timing.")
    path = Path("node_modules/hyperframes/dist/chunk-IL3GTCQY.js")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != "4b716838b5fd5b0b7923f27f7165a2b7a260d4d4140e20797c67af535e34f13a":
        raise ValueError("Revalidate the browser adapter when updating HyperFrames.")
    for old, new in (
        (b"var CLOSE_GRACE_MS = 1e3;", b"var CLOSE_GRACE_MS = 12e3;"),
        (b"var LAUNCH_TIMEOUT_MS = 3e4;", b"var LAUNCH_TIMEOUT_MS = 9e4;"),
        (b"puppeteer.launch({ ...options, signal,", b"puppeteer.launch({ timeout: LAUNCH_TIMEOUT_MS, ...options, signal,"),
    ):
        if data.count(old) != 1:
            raise ValueError("Unexpected browser timing contract.")
        data = data.replace(old, new)
    path.write_bytes(data)


if __name__ == "__main__":
    configure(sys.argv[1])
