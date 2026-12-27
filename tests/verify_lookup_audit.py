"""Verify search timing isolation with the real Pi extension and a loopback model."""

import asyncio
import json
import os
import shutil
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from pi_runtime.session import PiSession
from verify_pi_references import Fixture, PROJECT


def line(record):
    """Encode the private CLI record."""
    return "LOOKUP1 " + json.dumps(record, separators=(",", ":")) + "\n"


OK = {"calls": [[123456789, "ok"]], "pause": None, "filter": 200, "metadata": None,
      "covers": None, "rows": 1, "kept": 1, "frames": 0, "outcome": "ok"}
FAILED = {"calls": [[10, "DDGSException"], [20, "TimeoutException"]], "pause": 350010000,
          "filter": None, "metadata": None, "covers": None, "rows": None, "kept": None,
          "frames": None, "outcome": "TimeoutException"}
RECOVERED = {**OK, "calls": [[10, "Timeout"], [20, "ok"]], "pause": 350020000,
             "metadata": 40, "covers": 50, "frames": 1}
BAD = ["", line(OK)[:-1], line(OK) * 2, "foreign\n" + line(OK), "LOOKUP1 {\n",
       line(OK).replace("{", "{\"rows\":9,"), line({**OK, "extra": "private-marker"}),
       line({**OK, "outcome": "private-marker"}), line({**OK, "rows": True}),
       line({**OK, "kept": 7}), line({**OK, "filter": -1}), line({**OK, "calls": [[0, "ok"]] * 3}),
       line({**OK, "calls": [[65_000_000_001, "ok"]]}), line({**OK, "calls": [[1.5, "ok"]]})]
CASES = [("web_search", line(OK), OK), ("search", line(FAILED), FAILED),
         ("search", line(RECOVERED), RECOVERED), ("profile", line(OK), None),
         *(("web_search", bad, None) for bad in BAD)]
CHILD = """
import base64, io, json, sys
from pathlib import Path
action, index, _, options = sys.argv[1:]
sys.stderr.write(json.loads(Path("lines.json").read_bytes())[int(index)])
with Path("calls").open("a") as log:
    print(index, action, file=log)
if index == "1":
    print(json.dumps({"error": "Референс недоступен (TimeoutException)."}))
else:
    row = {"url": "https://www.instagram.com/p/first/", "likes": None, "comments": 0}
    reply = {"results": [row], "attempts": 2 if index == "2" else 1}
    if index == "2":
        from PIL import Image
        image = io.BytesIO()
        Image.new("RGB", (10, 10)).save(image, format="JPEG")
        reply["frames"] = [{"label": "cover-1", "jpeg": base64.b64encode(image.getvalue()).decode()}]
    print(json.dumps(reply))
"""


async def exercise(root, server):
    """Capture RPC results, persisted audit and the following provider request by call ID."""
    server.requests = []
    server.secret = root / "missing"
    server.rounds = [[{"action": "purpose", "input": "editorial"}],
                     [{"action": action, "input": str(i)} for i, (action, _, _) in enumerate(CASES)]]
    agent = root / ".pi/agent"
    agent.mkdir(parents=True)
    (agent / "models.json").write_text(json.dumps({"providers": {"fixture": {
        "baseUrl": f"http://127.0.0.1:{server.server_port}/v1", "api": "openai-completions",
        "apiKey": "offline", "models": [{"id": "offline-fixture", "input": ["text", "image"]}]}}}))
    (root / ".venv").symlink_to(sys.prefix)
    (root / "pi_runtime").mkdir()
    (root / "pi_runtime/instagram_reference.py").write_text(CHILD)
    (root / "lines.json").write_text(json.dumps([raw for _, raw, _ in CASES]))
    log, trace = root / "audit.jsonl", root / "trace.jsonl"
    env = {"HOME": str(root), "PATH": os.environ["PATH"], "LANG": "C.UTF-8",
           "PI_IDEA_REFERENCE_GROUP": str(root), "PI_IDEA_REFERENCE_SLOT": "1",
           "PI_STUDIO_TRACE_LOG": str(trace)}
    proc = await asyncio.create_subprocess_exec(
        shutil.which("pi"), "--mode", "rpc", "--provider", "fixture", "--model", "offline-fixture", "--offline",
        "--no-session", "--no-mcp", "--no-context-files", "--no-skills", "--no-extensions", "--approve",
        "--tools", "read,instagram_reference", "-e", PROJECT / ".pi/extensions/instagram-reference.ts",
        "-e", PROJECT / ".pi/extensions/tracing.ts",
        cwd=root, env=env, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
    session = PiSession(proc, "offline-fixture", 45, log)
    results = {}
    try:
        await session._send("prompt", message="Run offline checks")
        async with asyncio.timeout(45):
            while True:
                event = await session._read()
                if event["type"] == "agent_settled":
                    assert not event.get("aborted")
                    break
                if event.get("toolName") != "instagram_reference":
                    continue
                if event["type"] in ("tool_execution_start", "tool_execution_end"):
                    session._record_reference(event)
                if event["type"] == "tool_execution_end":
                    assert not event["isError"]
                    results[event["toolCallId"]] = event["result"]["content"]
    finally:
        await session._close()
    assert len(server.requests) == 3
    assert (root / "calls").read_text().splitlines() == [
        f"{i} " + ("compare" if action == "search" else action) for i, (action, _, _) in enumerate(CASES)]
    saved = {v["call_id"]: v for v in map(json.loads, log.read_bytes().splitlines()) if v["status"] != "started"}
    traced = {v["id"]: v for v in map(json.loads, trace.read_bytes().splitlines()) if v["event"] == "tool_end"}
    received = {m["tool_call_id"]: m["content"] for m in server.requests[2]["messages"] if m["role"] == "tool"}
    for i, (action, _, expected) in enumerate(CASES):
        key = f"call_1_{i}"
        audit = saved[key]
        assert audit["status"] == ("failed" if i == 1 else "returned")
        assert ("lookup" in audit) == (action != "profile")
        assert audit.get("lookup") == expected, (key, audit)
        assert traced[key]["audit"].get("lookup") == expected
        text = results[key][0]["text"]
        if i == 1:
            assert text == "Референс недоступен (TimeoutException). Используй другой источник или ранее полученные данные."
        else:
            assert json.loads(text) == {"results": [{"url": "https://www.instagram.com/p/first/",
                                                      "likes": None, "comments": 0}], "attempts": 2 if i == 2 else 1}
        assert text in received[key], (key, received[key])
    cover = results["call_1_2"]
    assert cover[1]["text"] == "cover-1" and cover[2]["data"] in str(server.requests[2]["messages"])
    assert "private-marker" not in log.read_text() + trace.read_text()
    assert all(token not in str(server.requests) for token in ("LOOKUP1", "123456789", "350010000", "private-marker"))
    print("Verified", len(CASES), "calls and", len(server.requests), "loopback requests")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as home, ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            asyncio.run(exercise(Path(home), server))
        finally:
            server.shutdown()
