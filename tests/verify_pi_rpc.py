"""Use real Pi and a loopback-only model to test large tool histories in Docker."""

import asyncio
import json
import os
import shutil
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image

from pi_runtime.session import PiSession
from workbench.infrastructure.composition import starter
from verify_codex_server import Responses, fixture


class Fixture(BaseHTTPRequestHandler):
    """Request real tools from Pi, never contact an inference service."""

    calls = 0

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert body["model"] == "offline-fixture"
        n = Fixture.calls
        Fixture.calls += 1
        if n == 0:
            prompts = [("read", {"path": str(self.server.work / f"{i}.png")}) for i in range(7)]
            prompts.append(("validate_composition", {"times": [0.5, 1.5]}))
            prompts.append(("image_generate", {"prompt": "local fixture"}))
            delta = {"role": "assistant", "tool_calls": [
                {"index": i, "id": f"call_{i}", "type": "function",
                 "function": {"name": name, "arguments": json.dumps(params)}}
                for i, (name, params) in enumerate(prompts)]}
        else:
            delta = {"role": "assistant", "content": "ok"}
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for value, stop in ((delta, None), ({}, "tool_calls" if not n else "stop")):
            event = {"id": "test", "object": "chat.completion.chunk", "model": "offline-fixture",
                     "choices": [{"index": 0, "delta": value, "finish_reason": stop}]}
            self.wfile.write(("data: " + json.dumps(event) + "\n\n").encode())
        self.wfile.write(b"data: [DONE]\n\n")


async def run(root, server, images):
    agent = root / ".pi/agent"
    agent.mkdir(parents=True)
    work = root / "work"
    work.mkdir()
    server.work = work
    trace = root / "trace.jsonl"
    starter(work / "source", 2)
    for i in range(7):
        Image.frombytes("RGB", (1024, 1024), os.urandom(3 << 20)).save(work / f"{i}.png")
    (agent / "models.json").write_text(json.dumps({"providers": {"fixture": {
        "baseUrl": f"http://127.0.0.1:{server.server_port}/v1", "api": "openai-completions",
        "apiKey": "offline", "models": [{"id": "offline-fixture", "input": ["text", "image"]}]}}}))
    env = {**fixture(root, images), "LANG": "C.UTF-8", "PI_STUDIO_TRACE_LOG": str(trace),
           "PI_STUDIO_IMAGE_DIR": str(work / "images"), "PI_EPHEMERAL_CODEX_IMAGES": "1",
           "PI_STUDIO_PROJECT": "/app", "PI_STUDIO_WORK_DIR": str(work)}
    proc = await asyncio.create_subprocess_exec(
        shutil.which("pi"), "--mode", "rpc", "--provider", "fixture", "--model", "offline-fixture", "--offline",
        "--no-session", "--no-mcp", "--no-context-files", "--no-skills", "--no-extensions", "--approve",
        "--tools", "read,validate_composition,image_generate", "-e", "/app/.pi/extensions/local-tools.ts",
        "-e", "/app/.pi/extensions/studio.ts", "-e", "/app/.pi/extensions/tracing.ts",
        cwd=root, env=env, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
    session = PiSession(proc, "offline-fixture", 180)
    try:
        await session._send("prompt", message="Run tools")
        tools = []
        async with asyncio.timeout(220):
            while True:
                event = await session._read()
                if event["type"] == "tool_execution_end":
                    assert not event.get("isError"), str(event)[:500]
                    tools.append(event["toolName"])
                if event["type"] == "agent_settled":
                    assert not event.get("aborted")
                    break
        print(session.rpc, tools)
        assert tools.count("read") == 7 and "validate_composition" in tools
        assert "image_generate" in tools and len(list((work / "images").glob("*.png"))) == 1
        assert len(images.images) == 1
        records = [json.loads(line) for line in trace.read_text().splitlines()]
        audit, = [e["audit"] for e in records if e["event"] == "tool_end" and e["tool"] == "image_generate"]
        assert audit["transport"] == "app-server" and audit["completed"] and audit["tool"] == "completed"
        assert audit["source"] == "result+file"
        assert images.png not in trace.read_text() and "private fixture" not in trace.read_text()
        assert Fixture.calls == 2 and session.rpc["max_history"] > 16 << 20
    finally:
        await session._close()


if __name__ == "__main__":
    # The worker mounts /tmp with noexec; use a disposable data volume for the CLI fixture.
    with (tempfile.TemporaryDirectory(dir="/app/data") as home,
          ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server,
          ThreadingHTTPServer(("127.0.0.1", 0), Responses) as images):
        threading.Thread(target=server.serve_forever, daemon=True).start()
        threading.Thread(target=images.serve_forever, daemon=True).start()
        asyncio.run(run(Path(home), server, images))
