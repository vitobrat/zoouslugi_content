"""Start an isolated native web/worker/MinIO stack for operator acceptance tests."""

import argparse
import contextlib
import json
import os
import secrets
import signal
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def export_receipts(folder: Path) -> None:
    """Keep actual dispatch intervals and session IDs, without prompts or credentials."""
    database = folder / "data/requests.sqlite"
    if not database.exists():
        return
    with contextlib.closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        rows = [dict(row) for row in db.execute(
            "SELECT id,kind,status,session_id,started,finished FROM wb_jobs ORDER BY created"
        )]
    summary = {}
    for kind in sorted({row["kind"] for row in rows}):
        subset = [r for r in rows if r["kind"] == kind]
        events = sorted((r[k], delta) for r in subset for k, delta in (("started", 1), ("finished", -1))
                        if r[k] is not None)
        active = peak = 0
        for _, change in events:
            active += change
            peak = max(active, peak)
        summary[kind] = {"jobs": len(subset), "ready": sum(r["status"] == "ready" for r in subset),
                         "sessions": len({r["session_id"] for r in subset if r["session_id"]}),
                         "peak_dispatched": peak}
    (folder / "job-receipts.json").write_text(json.dumps({"summary": summary, "jobs": rows}, indent=2))
    print("Worker receipts:", json.dumps(summary), flush=True)


def available_port(used: set[int]) -> int:
    """Reserve distinct ephemeral loopback ports during setup."""
    while True:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        if port not in used:
            used.add(port)
            return port


def wait_http(url: str, process: subprocess.Popen) -> None:
    """Fail visibly on an early daemon exit or startup deadline."""
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Process exited during startup: {process.returncode}")
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except OSError:
            pass
        time.sleep(0.15)
    raise TimeoutError(url)


def run(folder: Path, binary: Path, command: list[str]) -> int:
    """Run a supplied verification command against a fresh or preserved test store."""
    folder = folder.resolve()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if folder == (ROOT / "data").resolve() or (folder / "requests.sqlite").exists():
        raise ValueError("Use a separate acceptance directory.")
    ports = set()
    endpoint = f"127.0.0.1:{available_port(ports)}"
    console = f"127.0.0.1:{available_port(ports)}"
    api_port = available_port(ports)
    base = f"http://127.0.0.1:{api_port}"
    auth_file = folder / ".test-minio-secret"
    if not auth_file.exists():
        with open(os.open(auth_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as stream:
            stream.write(secrets.token_hex(32))
    password = auth_file.read_text().strip()
    common = {**os.environ, "PI_STUDIO_DATA": str(folder / "data"), "PI_MINIO_ENDPOINT": endpoint,
              "PI_MINIO_BUCKET": "pi-acceptance", "PI_MINIO_SECURE": "false",
              "PI_MINIO_ACCESS_KEY": "pi-test", "PI_MINIO_SECRET_KEY_FILE": str(auth_file),
              "PI_TEST_MINIO": "1", "PI_TEST_URL": base}
    common.pop("PI_MINIO_ACCESS_KEY_FILE", None)
    children = []
    with contextlib.ExitStack() as stack:
        def start(name: str, args: list[str], env: dict) -> subprocess.Popen:
            log = stack.enter_context((folder / f"{name}.log").open("ab"))
            proc = subprocess.Popen(args, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                    stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            children.append(proc)
            return proc

        try:
            minio = start("minio", [str(binary.resolve()), "server", str(folder / "objects"),
                                     "--address", endpoint, "--console-address", console], {
                **os.environ, "MINIO_ROOT_USER": "pi-test", "MINIO_ROOT_PASSWORD": password,
                "MINIO_BROWSER": "off", "GOMAXPROCS": "2",
            })
            wait_http(f"http://{endpoint}/minio/health/ready", minio)
            web = start("api", [sys.executable, "-m", "uvicorn", "main:create_app", "--factory",
                                "--host", "127.0.0.1", "--port", str(api_port), "--no-proxy-headers"], common)
            wait_http(f"{base}/healthz", web)
            worker = start("worker", [sys.executable, "-m", "workbench.worker"], common)
            print(json.dumps({"url": base, "minio": endpoint, "store": str(folder / "data"),
                              "web_pid": web.pid, "worker_pid": worker.pid}), flush=True)
            return subprocess.run(command, cwd=ROOT, env=common).returncode
        finally:
            for child in reversed(children):
                if child.poll() is None:
                    os.killpg(child.pid, signal.SIGTERM)
                    try:
                        child.wait(10)
                    except subprocess.TimeoutExpired:
                        os.killpg(child.pid, signal.SIGKILL)
                        child.wait()
            if (folder / "data/requests.sqlite").exists():
                with contextlib.suppress(sqlite3.OperationalError):
                    export_receipts(folder)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", required=True, type=Path)
    parser.add_argument("--minio", type=Path, default=ROOT / ".runtime/minio")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    tail = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not tail:
        parser.error("Provide a verification command after --")
    raise SystemExit(run(args.folder, args.minio, tail))
