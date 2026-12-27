"""Exercise the real Pi research tool with loopback model and offline public pages."""

import asyncio
import json
import os
import shutil
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pi_runtime
from pi_runtime.session import PiSession
from workbench.infrastructure.executor import _idea_evidence
from workbench.infrastructure.pi_instructions import instructions

PROJECT = Path(pi_runtime.__file__).resolve().parents[1]
FIRST = "https://www.instagram.com/p/first/"
ALIAS = "https://instagram.com/reel/first"
SECOND = "https://www.instagram.com/p/second/"
ARTICLE = "https://example.org/article"
CHOICE = {"action": "select", "input": FIRST, "observation": "Вопрос читателям", "comparison": "Больше ответов",
          "ads": [{"source": url, "offer": "Приглашение", "evidence": "Показ услуги", "action": "Выбрать"}
                  for url in (FIRST, SECOND, ARTICLE)],
          "roles": ["story", "marketing"], "supporting": [
              {"source": ARTICLE, "roles": ["language"], "observation": "Короткая реплика"}]}
INSPECT = {"action": "inspect", "input": FIRST, "question": "Что отвечают читатели?"}
PITCH = {"action": "concept", "input": "Мой сюжет", "argument": "Аргумент", "mechanism": "Контраст", "image": "Кадр"}
FIRST_DRAFT = {**PITCH, "input": "Закрытый черновик", "question": "Условие",
               "observation": "Следствие", "comparison": "Без условия"}
SECOND_DRAFT = {**PITCH, "question": "B"}
PICK = {"action": "concept", "input": "B"}
ROUNDS = [
    [{"action": "purpose", "input": "advertising"},
     {"action": "web_search", "input": "pet stories", "page": 2, "region": "us-en"},
     {"action": "search", "input": "фотографии питомцев"}, INSPECT],
    [{"action": "view", "input": FIRST}, {"action": "view", "input": FIRST, "start": 2},
     {"action": "view", "input": SECOND}, {**INSPECT, "question": ""}, INSPECT,
     {"action": "view", "input": ALIAS}, {"action": "view", "input": "https://www.instagram.com/p/unavailable/"}],
    [CHOICE, {"action": "web_read", "input": ARTICLE}, CHOICE],
    [{**CHOICE, "input": "https://example.org/unopened"},
     {**CHOICE, "supporting": [{**CHOICE["supporting"][0], "source": "https://example.org/unseen"}]},
     {**CHOICE, "roles": ["story"]}, {**CHOICE, "input": SECOND}, {**CHOICE, "ads": CHOICE["ads"][:1] * 3},
     {**CHOICE, "ads": [{**a, "source": "https://example.org/unseen"} for a in CHOICE["ads"]]},
     {**CHOICE, "ads": [{**CHOICE["ads"][0], "source": ALIAS}, *CHOICE["ads"][1:]]}],
    [FIRST_DRAFT, SECOND_DRAFT], [SECOND_DRAFT, PICK], [PICK, PITCH], [PITCH],
]
EDITORIAL = [
    [{"action": "purpose", "input": "editorial"}, {"action": "purpose", "input": "advertising"},
     {"action": "profile", "input": "demo"}, {"action": "web_search", "input": "story", "page": 2, "region": "us-en"}],
    [{"action": "view", "input": FIRST}, {"action": "view", "input": SECOND}],
    [CHOICE, {"action": "web_read", "input": ARTICLE}],
    [{"action": "select", "input": SECOND, "roles": ["story"],
      "observation": "Реплика", "comparison": "Развитие"}, PITCH],
    [PITCH],
    [{**PITCH, "difference": "Другое название"}],
    [{**PITCH, "input": "Новая история", "image": "Зеркало", "difference": "Отражение выдаёт героя"}],
]

PAGES = """
import base64, io, json, sys
from PIL import Image
action, arg, start, options = sys.argv[1:]
if action in ("compare", "profile"):
    result = {"results": [{"url": "https://www.instagram.com/p/first/", "likes": 12345, "comments": 75}]}
elif action == "web_search":
    assert json.loads(options) == {"page": 2, "region": "us-en"}
    result = {"results": [{"url": "https://example.org/article"}]}
elif action == "web_read":
    result = {"source": arg, "excerpt": "Example article " * 20}
elif action == "view" and "unavailable" in arg:
    result = {"error": "Unavailable", "cached": True}
elif action == "view":
    data = io.BytesIO()
    Image.new("RGB", (10, 10)).save(data, format="JPEG")
    result = {"source": arg, "caption": "Example caption", "total_items": 2, "last_item": int(start),
              "likes": 12345 if "first" in arg else None, "comments": 75 if "first" in arg else 0,
              "frames": [{"label": start, "jpeg": base64.b64encode(data.getvalue()).decode()}]}
else:
    raise ValueError(action)
print(json.dumps(result))
"""


class Fixture(BaseHTTPRequestHandler):
    """Request tools in several rounds and record what the model received."""

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        n = len(self.server.requests)
        self.server.requests.append(body)
        calls = self.server.rounds[n] if n < len(self.server.rounds) else []
        delta = {"role": "assistant", "content": "finished"}
        if calls:
            delta = {"role": "assistant", "tool_calls": [
                {"index": i, "id": f"call_{n}_{i}", "type": "function",
                 "function": {"name": "instagram_reference", "arguments": json.dumps(params)}}
                 for i, params in enumerate(calls)]}
            if n == 0:
                delta["tool_calls"].append({"index": len(calls), "id": "private_read", "type": "function",
                    "function": {"name": "read", "arguments": json.dumps({"path": str(self.server.secret)})}})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for value, stop in ((delta, None), ({}, "tool_calls" if calls else "stop")):
            event = {"id": "test", "object": "chat.completion.chunk", "model": "offline-fixture",
                     "choices": [{"index": 0, "delta": value, "finish_reason": stop}]}
            self.wfile.write(("data: " + json.dumps(event) + "\n\n").encode())
        self.wfile.write(b"data: [DONE]\n\n")


async def run(root, server, slot):
    server.requests = []
    server.rounds = EDITORIAL if slot == 3 else ROUNDS
    server.secret = root.parent / "claims/private"
    log = root / f"{slot}.jsonl"
    trace = root / "trace.jsonl"
    env = {"HOME": str(root), "PATH": os.environ["PATH"], "LANG": "C.UTF-8",
           "PI_IDEA_REFERENCE_GROUP": str(root.parent / "claims"), "PI_IDEA_REFERENCE_SLOT": str(slot),
           "PI_STUDIO_TRACE_LOG": str(trace),
           "PI_STUDIO_INSTAGRAM_REFERENCES": "1", "PI_STUDIO_IDEAS_ONLY": "1",
           "PI_STUDIO_PROJECT": str(PROJECT), "PI_STUDIO_WORK_DIR": str(root / "work")}
    proc = await asyncio.create_subprocess_exec(
        shutil.which("pi"), "--mode", "rpc", "--provider", "fixture", "--model", "offline-fixture", "--offline",
        "--no-session", "--no-mcp", "--no-context-files", "--no-skills", "--no-extensions", "--approve",
        "--tools", "read,ls,instagram_reference", "-e", PROJECT / ".pi/extensions/local-tools.ts",
        "-e", PROJECT / ".pi/extensions/instagram-reference.ts", "-e", PROJECT / ".pi/extensions/tracing.ts",
        "--append-system-prompt", PROJECT / "pi_runtime/idea_system.md",
        cwd=root, env=env, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
    session = PiSession(proc, "offline-fixture", 45, log)
    try:
        job = {"kind": "idea", "mode": "carousel", "slot": slot, "reference_group": "fixture"}
        await session._send("prompt", message=instructions(job, root / "work", {"text": "Расскажи об услуге"}))
        async with asyncio.timeout(45):
            while True:
                event = await session._read()
                if event["type"] in ("tool_execution_start", "tool_execution_end"):
                    if event["toolName"] == "read":
                        if event["type"] == "tool_execution_end":
                            assert event["isError"]
                        continue
                    assert not event.get("isError"), str(event)[:400]
                    session._record_reference(event)
                if event["type"] == "agent_settled":
                    assert not event.get("aborted")
                    break
    finally:
        await session._close()
    records = list(map(json.loads, log.read_text().splitlines()))
    assert len(server.requests) == len(server.rounds) + 1
    skill = PROJECT / "workbench/infrastructure/idea_skills/no-ai-slop"
    for request in server.requests:
        payload = json.dumps(request["messages"], ensure_ascii=False)
        for name in ("SKILL.md", "eval.md", "huy-tieu-ru.md"):
            document = json.dumps((skill / name).read_text(), ensure_ascii=False)[1:-1]
            assert payload.count(document) == 1, name
    assert "12345" in str(server.requests[1]["messages"])
    assert "Example caption" in str(server.requests[-1]["messages"])
    assert "Example article" in str(server.requests[-1]["messages"])
    assert "PRIVATE_EVIDENCE" not in str(server.requests)
    assert {t["function"]["name"] for t in server.requests[0]["tools"]} == {"read", "ls", "instagram_reference"}
    if slot == 3:
        assert records[1]["purpose"] == "editorial" and "skill" not in records[1]
        assert records[3]["status"] == "failed"
        assert [e["status"] for e in records if e.get("call_id") in {"call_2_0", "call_3_1"}] == [
            "started", "failed", "started", "failed"]
        assert [e["duplicate"] for e in records if e["status"] == "compare"] == [True, True]
        assert records[-1]["status"] == "committed" and records[-1]["checked"] == 1
        assert "example" not in records[-1]
        return "committed"
    assert "Public replies" in str(server.requests[-1]["messages"])
    browser, = [e for e in records if e.get("browser", {}).get("opened")]
    assert browser["responses"] == 1 and browser["browser"]["outcome"] == "partial"
    assert any(e.get("audit", {}).get("responses") == 1 for e in map(json.loads, trace.read_text().splitlines()))
    decisions = [e for e in records if e["status"] in {"selected", "failed"}
                 and e["call_id"].startswith(("call_0_", "call_1_", "call_2_", "call_3_"))]
    assert [e["status"] for e in decisions[:-1]] == ["failed"] * 11, decisions
    if decisions[-1]["status"] == "selected":
        choice = decisions[-1]
        assert _idea_evidence(log, session.session_id, {})[0] == choice
        steps = [e for e in records[-14:] if e["status"] != "started"]
        assert [e["status"] for e in steps] == [
            "draft", "failed", "draft", "failed", "compare", "failed", "committed"]
        assert [e["id"] for e in steps[:5:2]] == ["A", "B", "B"]
        assert [e["turn"] for e in steps[:5:2]] == [5, 6, 7]
        assert steps[4]["checked"] == 0 and steps[4]["example"]
        assert "Закрытый черновик" not in log.read_text()
        assert "Закрытый черновик" not in (root.parent / "claims/concepts.json").read_text()
        assert records[-1]["status"] == "committed" and records[-1]["concept"]["story"] == "Мой сюжет"
        assert choice["supporting"][0]["source"] == ARTICLE and choice["roles"] == CHOICE["roles"]
        assert choice["source"] == FIRST and (choice["likes"], choice["comments"]) == (12345, 75)
        assert choice["compared"] == [
            {"source": FIRST, "likes": 12345, "comments": 75},
            {"source": SECOND, "likes": None, "comments": 0},
            {"source": ARTICLE, "likes": None, "comments": None},
        ]
    else:
        assert "Другой автор" in decisions[-1]["error"]
    assert any(e.get("error") == "Unavailable" and e.get("cached") for e in decisions)
    return decisions[-1]["status"]


async def author(home, slot):
    with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server:
        root = home / str(slot)
        for name in (".pi/agent", "pi_runtime", "work"):
            (root / name).mkdir(parents=True)
        (root / ".venv").symlink_to(sys.prefix)
        (root / "content_skills").symlink_to(PROJECT / "content_skills")
        (root / "pi_runtime/concept_board.py").symlink_to(PROJECT / "pi_runtime/concept_board.py")
        (root / "pi_runtime/instagram_reference.py").write_text(PAGES)
        (root / "pi_runtime/reference_browser.py").write_text("""
import json, sys
print(json.dumps({"source": sys.argv[1], "replies": ["Public replies"],
                  "browser": {"outcome": "partial", "opened": True}}))
""")
        (root / ".pi/agent/models.json").write_text(json.dumps({"providers": {"fixture": {
            "baseUrl": f"http://127.0.0.1:{server.server_port}/v1", "api": "openai-completions",
            "apiKey": "offline", "models": [{"id": "offline-fixture", "input": ["text", "image"]}]}}}))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return await run(root, server, slot)


async def verify():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        (home / "claims").mkdir()
        (home / "claims/private").write_text("PRIVATE_EVIDENCE")
        decisions = await asyncio.gather(author(home, 1), author(home, 2))
        assert sorted(decisions) == ["failed", "selected"]
        assert await author(home, 3) == "committed"
        print("Parallel selections:", decisions)


if __name__ == "__main__":
    asyncio.run(verify())
