"""Check worker ownership without taking the lock or opening a writable DB."""

import os
from pathlib import Path


def main() -> bool:
    lock = (Path(os.environ["PI_STUDIO_DATA"]) / ".worker.lock").stat()
    identity = f"{os.major(lock.st_dev):02x}:{os.minor(lock.st_dev):02x}:{lock.st_ino}"
    for row in Path("/proc/locks").read_text().splitlines():
        fields = row.split()
        if len(fields) >= 6 and fields[1:4] == ["FLOCK", "ADVISORY", "WRITE"] and fields[5] == identity:
            argv = Path(f"/proc/{int(fields[4])}/cmdline").read_bytes().split(b"\0")
            return b"workbench.worker" in argv
    return False


if __name__ == "__main__":
    try:
        raise SystemExit(0 if main() else 1)
    except FileNotFoundError:
        raise SystemExit(1) from None
