"""Share heavyweight author-shell and export capacity across worker processes."""

import fcntl
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

_LOCK_ROOT = Path("/tmp") / f"pi-render-slots-{os.getuid()}"


@contextmanager
def render_slot() -> Iterator[int]:
    """Hold one kernel-released slot until export or sandbox exit."""
    count = int(os.environ.get("PI_RENDER_SLOTS", "2"))
    if not 1 <= count <= 16:
        raise ValueError("PI_RENDER_SLOTS должно быть от 1 до 16.")
    # Pi's child env deliberately omits host TMPDIR; both processes need the same locks.
    root = _LOCK_ROOT
    root.mkdir(mode=0o700, exist_ok=True)
    if root.is_symlink() or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
        raise ValueError("Недоступен закрытый каталог блокировок рендера.")
    while True:
        for index in range(count):
            fd = os.open(root / str(index), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
            try:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    continue
                yield fd
                return
            finally:
                os.close(fd)
        time.sleep(0.15)
