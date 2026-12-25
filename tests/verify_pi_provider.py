"""Verify HTTP and stream failures with real Pi and a loopback-only server."""

import asyncio
import json
import os
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from pi_runtime import PiError, PiSession


class Fixture(BaseHTTPRequestHandler):
    """Return one opaque HTTP error and one error inside an accepted stream."""

    calls = 0

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        Fixture.calls += 1
        if Fixture.calls == 1:
            self.send_response(403)
            self.send_header("Content-Type", "application/json")
            self.send_header("Retry-After", "45")
            data = b'{"error":{"message":"private-body"}}'
        else:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            data = (b'event: response.failed\ndata: {"type":"response.failed","response":{"status":"failed",'
                    b'"error":{"code":"server_is_overloaded","message":"private-body"}}}\n\n')
        self.send_header("Set-Cookie", "private-cookie")
        self.end_headers()
        self.wfile.write(data)


async def run(root, server):
    agent = root / ".pi/agent"
    agent.mkdir(parents=True)
    (root / ".pi/settings.json").write_bytes(Path("/app/.pi/settings.json").read_bytes())
    (agent / "models.json").write_text(json.dumps({"providers": {"fixture": {
        "baseUrl": f"http://127.0.0.1:{server.server_port}/v1", "api": "openai-responses",
        "apiKey": "offline", "models": [{"id": "offline-fixture"}]}}}))
    for index in (1, 2):
        ready = root / f"ready{index}"
        trace = root / f"{index}.jsonl"
        facts = ready.with_suffix(".provider")
        env = {"HOME": str(root), "PATH": os.environ["PATH"], "PI_STUDIO_PROJECT": "/app",
               "PI_STUDIO_FENCE_READY": str(ready), "PI_STUDIO_TRACE_LOG": str(trace)}
        proc = await asyncio.create_subprocess_exec(
            "pi", "--mode", "rpc", "--provider", "fixture", "--model", "offline-fixture", "--offline",
            "--no-session", "--no-mcp", "--no-context-files", "--no-skills", "--no-extensions", "--approve",
            "--tools", "read", "-e", "/app/.pi/extensions/studio.ts", "-e", "/app/.pi/extensions/tracing.ts",
            cwd=root, env=env, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
        session = PiSession(proc, "offline-fixture", 30, provider_log=facts)
        try:
            await session.ask("Check error handling.")
            raise AssertionError("Unexpected success")
        except PiError as exc:
            print(exc)
            info = exc.diagnostic
            assert info and info["request"] == 1 and Fixture.calls == index
            assert "private-" not in str(exc) + str(info) + facts.read_text() + trace.read_text()
            if index == 1:
                assert info["http_status"] == 403 and info["retry_seconds"] == 45
            else:
                assert info["code"] == "server_is_overloaded" and info["category"] == "overload"
                assert "http_status" not in info and "retry_seconds" not in info
        finally:
            await session._close()


if __name__ == "__main__":
    with (tempfile.TemporaryDirectory() as home,
          ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server):
        threading.Thread(target=server.serve_forever, daemon=True).start()
        asyncio.run(run(Path(home), server))
