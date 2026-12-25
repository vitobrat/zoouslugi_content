"""Exercise the Pi RPC boundary without a subscription or model call."""

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

from pi_runtime import PiError, open_pi_session


@pytest.fixture
def fake_pi(tmp_path, monkeypatch):
    # A separate process exercises framing, cancellation, EOF and child cleanup.
    binary = tmp_path / "pi"
    binary.write_text(f"#!{sys.executable}\n" + r'''
import json, os, sys, time
from pathlib import Path

root = Path(__file__).parent
history = []
def emit(value):
    print(json.dumps(value, ensure_ascii=False), flush=True)

for line in sys.stdin.buffer:
    req = json.loads(line)
    ack = {"type":"response", "id":req["id"], "command":req["type"], "success":True}
    if req["type"] == "get_state":
        (root / "startup").write_text(json.dumps([sys.argv, os.getcwd(), os.getpid(), "OPENAI_API_KEY" in os.environ]))
        emit({**ack, "data":{"sessionId":"test-session", "model":{"provider":"openai-codex", "id":"test-model"}, "thinkingLevel":"high"}})
        continue
    text = req["message"]
    history.append(text)
    if req.get("images"):
        (root / "image").write_text(json.dumps(req["images"]))
    if text == "eof":
        sys.exit(0)
    if text == "bad-json":
        print("not json", flush=True)
        continue
    if text == "reject":
        emit({**ack, "success":False, "error":"private provider output"})
        continue
    if text == "wrong-id":
        ack["id"] = "unrelated"
    ack["data"] = {"disposition":"handled" if text == "handled" else "started"}
    if text != "early-events":
        emit(ack)
    if text.startswith("IMAGE_"):
        emit({"type":"tool_execution_end","toolName":"image_generate","isError":True,
              "result":{"content":[{"type":"text","text":text + ": private provider data"}]}})
        continue
    if text == "hang":
        (root / "pending").touch()
        time.sleep(30)
    if text == "references":
        for key, args, audit in (
            ("a", {"action": "search", "input": "груминг"}, {"status": "returned", "results": []}),
            ("b", {"action": "view", "input": "https://www.instagram.com/reel/example/"},
             {"status": "returned", "frames": ["1/1 0.0 с из 6.0 с"]}),
            ("c", {"action": "view", "input": "bad"}, {"status": "failed", "error": "unavailable"}),
        ):
            base = {"toolCallId": key, "toolName": "instagram_reference"}
            emit({**base, "type": "tool_execution_start", "args": args})
            emit({**base, "type": "tool_execution_end", "result": {"details": {"audit": audit},
                  "content": [{"type": "image", "data": "private-image"}]}})
        emit({"toolCallId": "d", "toolName": "instagram_reference", "type": "tool_execution_start",
              "args": {"action": "search", "input": "без ответа"}})
        sys.exit(0)
    if text == "provider-error":
        for i in range(3):
            emit({"type":"message_end","message":{"role":"assistant","stopReason":"toolUse"}})
        emit({"type":"message_end","message":{"role":"assistant","stopReason":"error",
              "errorMessage":"WebSocket closed 1006 private-error"}})
        emit({"type":"agent_settled","aborted":True})
        continue
    emit({"type":"message_end","message":{"role":"assistant","provider":"openai-codex","model":"test-model",
          "stopReason":"error" if text == "model-error" else "stop",
          "content":[{"type":"thinking","thinking":"private reasoning"},{"type":"text","text":" / ".join(history)}]}})
    if text.startswith("history-"):
        size = int(text.split("-")[1])
        sys.stdout.write('{"type":"agent_end","messages":[')
        for i in range(size):
            if i:
                sys.stdout.write(",")
            sys.stdout.write('{"data":"' + "A" * (1024 * 1024) + '"}')
        print("],\"extra\":true}", flush=True)
    elif text == "broken-history":
        print('{"type":"agent_end","messages":["' + "A"*80000 + '",]}', flush=True)
    elif text == "truncated":
        sys.stdout.write('{"type":"agent_end","messages":[')
        sys.exit(0)
    elif text == "encoding":
        sys.stdout.buffer.write(b"\xff\n")
        sys.stdout.flush()
    else:
        emit({"type":"agent_end"})
    if text == "no-settled":
        sys.exit(0)
    emit({"type":"agent_settled","aborted":text == "aborted"})
    if text == "early-events":
        emit(ack)
''')
    binary.chmod(0o700)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    return tmp_path


def test_conversation_preserves_context_and_uses_terminal_events(fake_pi):
    async def exercise():
        async with open_pi_session(model="test-model", project_tools=False) as agent:
            assert agent.session_id == "test-session"
            text = "Первый кадр\nвторая строка\u2028в том же сообщении"
            assert await agent.ask(text, png=b"\x89PNG\r\n\x1a\n") == text
            assert await agent.ask("early-events") == text + " / early-events"
        with pytest.raises(PiError):
            await agent.ask("already closed")

    asyncio.run(exercise())
    argv, cwd, pid, has_api_key = json.loads((fake_pi / "startup").read_text())
    assert {"--no-tools", "--no-mcp", "--no-context-files", "--no-session", "--no-extensions"} <= set(argv)
    assert not has_api_key and not Path(cwd).exists()
    assert not Path(f"/proc/{pid}").exists()
    assert json.loads((fake_pi / "image").read_text())[0]["data"] == "iVBORw0KGgo="


@pytest.mark.parametrize("code", [
    "IMAGE_TOOL_NOT_CALLED", "IMAGE_TOOL_FAILED", "IMAGE_TURN_FAILED", "IMAGE_OUTPUT_MISSING",
    "IMAGE_SERVER_PROTOCOL", "IMAGE_SERVER_TIMEOUT", "IMAGE_SERVER_CLOSED", "IMAGE_SERVER_BUSY",
])
def test_image_error_keeps_stage_without_leaking_provider_text(fake_pi, code):
    async def exercise():
        async with open_pi_session(model="test-model") as agent:
            with pytest.raises(PiError, match=code) as exc:
                await agent.ask(code)
            assert "private provider data" not in str(exc.value)

    asyncio.run(exercise())


def test_default_uses_trusted_project_even_from_another_directory(fake_pi, monkeypatch):
    monkeypatch.chdir(fake_pi)

    async def exercise():
        async with open_pi_session(model="test-model") as agent:
            assert await agent.ask("ready") == "ready"

    asyncio.run(exercise())
    argv, cwd, _, has_api_key = json.loads((fake_pi / "startup").read_text())
    assert Path(cwd) == Path(__file__).resolve().parents[1]
    assert "--approve" in argv and "--no-tools" not in argv and "--no-session" in argv
    assert not has_api_key


def test_reference_audit_survives_interrupted_turn_without_media(fake_pi):
    log = fake_pi / "instagram.jsonl"

    async def exercise():
        async with open_pi_session(model="test-model", reference_log=log) as agent:
            with pytest.raises(PiError):
                await agent.ask("references")

    asyncio.run(exercise())
    raw = log.read_text()
    assert "private-image" not in raw
    records = [json.loads(line) for line in raw.splitlines()]
    assert [r["call_id"] for r in records] == ["a", "a", "b", "b", "c", "c", "d"]
    assert records[0]["query"] == "груминг" and records[1]["results"] == []
    assert records[3]["frames"] == ["1/1 0.0 с из 6.0 с"]
    assert records[5]["status"] == "failed" and records[-1]["status"] == "started"


def test_provider_failure_has_request_number_and_no_stale_http_status(fake_pi):
    async def exercise():
        async with open_pi_session(model="test-model") as agent:
            agent._provider_log = fake_pi / "provider"
            agent._provider_log.write_text(json.dumps({"request": 3, "status": 429, "retry": 4}))
            with pytest.raises(PiError, match="запрос №4.*WebSocket 1006") as failure:
                await agent.ask("provider-error")
            assert "private" not in str(failure.value)
            assert failure.value.diagnostic == {"category": "stream", "request": 4, "stop": "error",
                                                "websocket_close": 1006, "has_detail": True}
        async with open_pi_session(model="test-model") as agent:
            with pytest.raises(PiError, match="не сообщил причину") as failure:
                await agent.ask("model-error")
            assert failure.value.diagnostic["has_detail"] is False

    asyncio.run(exercise())


@pytest.mark.parametrize("request_text", ["eof", "reject", "bad-json", "wrong-id", "aborted", "model-error", "handled"])
def test_failed_turn_cannot_be_reused_or_confused_with_success(fake_pi, request_text):
    async def exercise():
        async with open_pi_session(model="test-model") as agent:
            with pytest.raises(PiError) as failure:
                await agent.ask(request_text)
            assert "private" not in str(failure.value)
            with pytest.raises(PiError, match="закрыт"):
                await agent.ask("next")

    asyncio.run(exercise())


def test_reject_model_substitution_before_prompt(fake_pi):
    async def exercise():
        with pytest.raises(PiError, match="модель"):
            async with open_pi_session(model="another-model"):
                pytest.fail("Model mismatch reached the caller.")

    asyncio.run(exercise())


def test_large_rpc_history_is_streamed_before_settlement(fake_pi):
    async def consume(size):
        async with open_pi_session(model="test-model", project_tools=False) as agent:
            assert await agent.ask(f"history-{size}") == f"history-{size}"
            assert agent.rpc["max_history"] > size * 1024 ** 2
            assert (await agent.ask("next")).endswith(" / next")

    async def exercise():
        for sizes in ((1, 15, 16, 17), (32, 64, 128, 24)):
            await asyncio.gather(*(consume(size) for size in sizes))

    asyncio.run(exercise())


@pytest.mark.parametrize("kind,detail", [
    ("broken-history", "JSON"), ("truncated", "Оборвано"), ("encoding", "UTF-8"), ("no-settled", "завершился"),
])
def test_invalid_stream_after_final_answer_fails(fake_pi, kind, detail):
    async def run():
        async with open_pi_session(model="test-model", project_tools=False) as agent:
            with pytest.raises(PiError, match=detail):
                await agent.ask(kind)
    asyncio.run(run())


@pytest.mark.parametrize("cancel", [False, True])
def test_stalled_turn_is_not_replayed_and_process_is_reaped(fake_pi, cancel):
    async def exercise():
        async with open_pi_session(model="test-model", timeout=3 if cancel else 1) as agent:
            task = asyncio.create_task(agent.ask("hang"))
            async with asyncio.timeout(2):
                while not (fake_pi / "pending").exists():
                    await asyncio.sleep(0.01)
            with pytest.raises(PiError, match="обрабатывает"):
                await agent.ask("parallel")
            if cancel:
                task.cancel()
            with pytest.raises(asyncio.CancelledError if cancel else TimeoutError):
                await task
        _, _, pid, _ = json.loads((fake_pi / "startup").read_text())
        assert not Path(f"/proc/{pid}").exists()

    asyncio.run(exercise())
