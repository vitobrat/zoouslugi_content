"""Run the pinned renderer in a disposable, offline Linux namespace."""

import os
import shutil
import signal
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def sandbox_command(work: Path, command: list[str]) -> list[str]:
    """Expose the render inputs, local binaries and one writable directory."""
    binary = shutil.which("bwrap") or str(ROOT / ".runtime/bubblewrap/usr/bin/bwrap")
    node = shutil.which("node")
    if not node:
        raise ValueError("Для рендера нужен Node.js.")
    args = [binary, "--die-with-parent", "--new-session", "--unshare-all"]
    for path in ("/usr", "/lib", "/lib64"):
        if Path(path).exists():
            args.extend(["--ro-bind", path, path])
    args.extend(["--proc", "/proc", "--dev", "/dev", "--size", "536870912", "--tmpfs", "/tmp",
                 "--dir", "/home", "--dir", "/app"])
    for path in ("renderer", "node_modules", ".runtime/browser", ".runtime/browser.json"):
        args.extend(["--ro-bind", str(ROOT / path), f"/app/{path}"])
    return args + ["--ro-bind", node, "/node", "--bind", str(work), "/work", "--chdir", "/work", "--",
                   "/usr/bin/prlimit", "--nproc=2048:2048", "--", *command]


def controlled_process(command: list[str], timeout: int) -> subprocess.CompletedProcess:
    """Stop the complete render process group when its deadline expires."""
    process = subprocess.Popen(
        command, env={"PATH": "/usr/bin:/bin", "HOME": "/tmp", "LANG": "C.UTF-8", "CI": "1"},
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
    )
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as error:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        raise ValueError("Истекло время рендера.") from error
    if process.returncode:
        raise ValueError("Ошибка рендера: " + stderr.decode(errors="replace")[-1800:])
    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
