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
    if text == "hang":
        (root / "pending").touch()
        time.sleep(30)
    emit({"type":"message_end","message":{"role":"assistant","provider":"openai-codex","model":"test-model",
          "stopReason":"error" if text == "model-error" else "stop",
          "content":[{"type":"thinking","thinking":"private reasoning"},{"type":"text","text":" / ".join(history)}]}})
    emit({"type":"agent_end"})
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
