"""Check evidence gaps and independent retry of local OTLP delivery."""

import asyncio
import gzip
import hashlib
import json
import threading
import time
from uuid import uuid4

import pytest
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest, ExportTraceServiceResponse,
)

from workbench.application.services import Workbench
from workbench.infrastructure import readiness, tracing
from workbench.infrastructure.repository import SQLite
from workbench.migrate import upgrade
from workbench.worker import Worker
from workbench_harness import Studio, uid


def attempt(root, monkeypatch, events, tail=b"", *, error=None):
    """Run the actual journal lifecycle with controlled Pi event bytes."""
    monkeypatch.setenv("PI_TRACING", "1")
    root.mkdir(exist_ok=True, parents=True)
    receipt = {"id": uid(), "attempt": uuid4().hex, "kind": "creative", "mode": "carousel",
               "slot": 1, "model": "fixture", "thinking": "high", "started": 1}
    path = tracing.begin(root, receipt, {"generation_id": uid()})
    with path.open("ab") as stream:
        for i, event in enumerate(events):
            stream.write(json.dumps({"time": 1100 + i, **event}).encode() + b"\n")
        stream.write(tail)
    if tail:
        error = "TimeoutError"
    receipt.update(finished=2, phase="pi", outcome="failed" if error else "ready",
                   session_id="pi-fixture", error_type=error)
    tracing.finish(path, receipt)
    return path


def metadata(root):
    """Read the exact serialized attributes exposed to Phoenix."""
    return json.loads(next(a.value.string_value for a in root.attributes if a.key == "metadata"))


REQUEST = {"event": "request", "input": []}
RESPONSE = {"event": "response", "stopReason": "stop", "content": [{"type": "text", "text": "OK"}]}


@pytest.mark.parametrize("saved", [True, False])
@pytest.mark.parametrize("location", ["request", "tool_end"])
def test_missing_media_is_incomplete(tmp_path, monkeypatch, location, saved):
    image = {"sha256": hashlib.sha256(b"abc").hexdigest(), "size": 3, "saved": saved}
    events = [REQUEST, RESPONSE]
    if location == "request":
        events[0] = {"event": "request", "input": [{"content": [{"type": "input_image", "image_url": image}]}]}
    else:
        events = [REQUEST, {**RESPONSE, "stopReason": "toolUse"},
                  {"event": "tool_start", "tool": "read", "args": {}, "id": "T"},
                  {"event": "tool_end", "id": "T", "content": [{"type": "image", **image}]},
                  REQUEST, RESPONSE]
    path = attempt(tmp_path, monkeypatch, events)
    if saved:
        folder = path.with_suffix(".jsonl.media")
        folder.mkdir()
        (folder / image["sha256"]).write_bytes(b"abc")
    spans = list(tracing.spans(path))
    assert metadata(spans[0])["incomplete"] is (not saved)


@pytest.mark.parametrize("tail", [b"{", b"{\"event\":\"response\",\"content\":\"\xd0"])
def test_torn_pi_write_preserves_finish_and_prior_spans(tmp_path, monkeypatch, tail):
    path = attempt(tmp_path, monkeypatch, [REQUEST, RESPONSE, REQUEST], tail)
    assert tail in path.read_bytes()
    agent, first, last = tracing.spans(path)
    assert metadata(agent)["incomplete"] and agent.status.message == "TimeoutError"
    assert not first.status.message and last.status.message == "Interrupted"
    assert not any(a.key == "output.value" for a in agent.attributes)
    assert json.loads(path.read_bytes().splitlines()[-1])["event"] == "finish"


@pytest.mark.parametrize("stop", ["error", "interrupted", "before_request", "stop"])
def test_repair_does_not_report_rejected_answer_as_final(tmp_path, monkeypatch, stop):
    events = [{"event": "prompt", "prompt": "Make"}, REQUEST, RESPONSE,
              {"event": "prompt", "prompt": "Repair"}]
    if stop != "before_request":
        events.append(REQUEST)
    if stop in {"stop", "error"}:
        events.append({"event": "response", "stopReason": stop,
                       "content": [{"type": "text", "text": "Updated"}] if stop == "stop" else []})
    path = attempt(tmp_path, monkeypatch, events, error="PiError" if stop != "stop" else None)
    root, first, *repair = tracing.spans(path)
    assert "OK" in str(first.attributes)
    if stop != "before_request":
        assert bool(repair[0].status.message) == (stop != "stop")
    output = [a.value.string_value for a in root.attributes if a.key == "output.value"]
    assert output == (["Updated"] if stop == "stop" else [])


def test_no_finish_no_export(tmp_path, monkeypatch):
    path = attempt(tmp_path, monkeypatch, [REQUEST, RESPONSE])
    path.write_bytes(b"\n".join(path.read_bytes().splitlines()[:-1]) + b"\n")
    with pytest.raises(ValueError, match="Incomplete attempt"):
        list(tracing.spans(path))


def test_corrupt_middle_cannot_join_unrelated_events(tmp_path, monkeypatch):
    path = attempt(tmp_path, monkeypatch, [REQUEST, RESPONSE])
    lines = path.read_bytes().splitlines(keepends=True)
    lines.insert(2, b"{\n")
    path.write_bytes(b"".join(lines))
    with pytest.raises(ValueError):
        list(tracing.spans(path))


def test_unrelated_saved_flag_is_not_missing_media(tmp_path, monkeypatch):
    path = attempt(tmp_path, monkeypatch, [{"event": "request", "input": [{"saved": False}]}, RESPONSE])
    assert not metadata(next(tracing.spans(path)))["incomplete"]


def test_retry_failure_sequence(tmp_path, monkeypatch):
    """Only acknowledge a pending attempt after a complete collector response."""
    path = attempt(tmp_path, monkeypatch, [REQUEST, RESPONSE])
    marker = path.with_suffix(".pending")
    requests = []
    sequence = [429, 503, "partial", "timeout", "ok"]

    class Collector:
        def __init__(self, *args, **kwargs):
            self.step = sequence[len(requests)]
            self.status = self.step if isinstance(self.step, int) else 200

        def request(self, method, url, data, headers):
            requests.append(ExportTraceServiceRequest.FromString(gzip.decompress(data)))

        def getresponse(self):
            if self.step == "timeout":
                raise TimeoutError
            return self

        def read(self):
            reply = ExportTraceServiceResponse()
            if self.step == "partial":
                reply.partial_success.rejected_spans = 1
            return reply.SerializeToString()

        def close(self):
            pass

    async def once(delay):
        assert delay == (2 if len(requests) == len(sequence) else 30)
        raise asyncio.CancelledError

    monkeypatch.setattr(tracing, "HTTPConnection", Collector)
    monkeypatch.setattr(asyncio, "sleep", once)
    for step in sequence:
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(tracing.forward(tmp_path))
        assert marker.exists() == (step != "ok") and path.exists()
    assert len(requests) == len(sequence) and all(req == requests[0] for req in requests)


def test_worker_progress_while_export_blocked(tmp_path, monkeypatch):
    """Block the transport until a new real SQLite job commits."""
    studio = Studio(tmp_path)
    upgrade(studio.store)
    service = Workbench(SQLite(studio.store), studio.objects)
    root = studio.store / "attempts"
    path = attempt(root, monkeypatch, [REQUEST, RESPONSE])
    marker = path.with_suffix(".pending")
    entered, release = threading.Event(), threading.Event()

    class SlowCollector:
        status = 200

        def __init__(self, *args, **kwargs):
            pass

        def request(self, *args):
            entered.set()
            assert release.wait(8)

        def getresponse(self):
            return self

        def read(self):
            return b""

        def close(self):
            pass

    async def no_login(_):
        await asyncio.Future()

    async def run():
        worker = asyncio.create_task(Worker(studio.store, studio.executor).run_forever())
        try:
            async with asyncio.timeout(8):
                assert await asyncio.to_thread(entered.wait, 4)
                start = time.monotonic()
                key = uid()
                await service.create(key, "carousel", "Тест", [], idea_count=1)
                while (await service.view("generation", key))["status"] != "ready":
                    await asyncio.sleep(0.01)
                print("committed during blocked export (s)", time.monotonic() - start)
                assert marker.exists() and len(studio.executor.calls) == 1
                release.set()
                while marker.exists():
                    await asyncio.sleep(0.01)
                assert path.exists() and len(studio.executor.calls) == 1
        finally:
            release.set()
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)

    monkeypatch.setattr(tracing, "HTTPConnection", SlowCollector)
    monkeypatch.setattr(readiness, "monitor", no_login)
    asyncio.run(run())
