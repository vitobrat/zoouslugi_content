"""Verify the Pi extension and offline delivery boundary with no model access."""

import asyncio
import gzip
import json
import os
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import pytest

from workbench.infrastructure import tracing

ROOT = Path(__file__).resolve().parents[1]


def journal(tmp_path, monkeypatch):
    monkeypatch.setenv("PI_TRACING", "1")
    receipt = {"id": str(uuid4()), "attempt": uuid4().hex, "kind": "idea", "mode": "carousel",
               "slot": 2, "model": "fixture", "thinking": "high", "started": time.time()}
    generation = str(uuid4())
    path = tracing.begin(tmp_path, receipt, {"generation_id": generation})
    subprocess.run(["node", "--input-type=module"], cwd=ROOT, check=True, text=True,
                   env={**os.environ, "PI_STUDIO_TRACE_LOG": str(path)}, input="""
import assert from "node:assert/strict";
import register from "./.pi/extensions/tracing.ts";
const hooks = {};
register({on(name, fn) {hooks[name] = fn;}});
hooks.session_start();
hooks.before_agent_start({prompt: "Бриф"});
const input = [{role:"developer", content:"Правила"}, {role:"user", content:"Бриф"},
  {type:"reasoning", encrypted_content:"private-blob", summary:"private-summary"}];
const payload = {model:"fixture", input, headers:{authorization:"private-header"}};
const before = structuredClone(payload);
assert.equal(hooks.before_provider_request({payload}), undefined);
assert.deepEqual(payload, before);
hooks.after_provider_response({status:200, headers:{cookie:"private-cookie"}});
hooks.message_end({message:{role:"assistant", stopReason:"toolUse", content:[
  {type:"thinking", thinking:"private-thinking"}, {type:"toolCall", name:"read", arguments:{path:"voice.md"}}]}});
hooks.tool_execution_start({toolCallId:"a", toolName:"read", args:{path:"voice.md"}});
hooks.tool_execution_start({toolCallId:"b", toolName:"instagram_reference", args:{action:"view"}});
hooks.tool_execution_end({toolCallId:"b", toolName:"instagram_reference", result:{content:[
  {type:"image", mimeType:"image/jpeg", data:"YWJj"}], details:{audit:{frames:["1/3"]}}}});
hooks.tool_execution_end({toolCallId:"a", toolName:"read", result:{content:[
  {type:"text", text:"Пример Bearer private-token"}]}});
hooks.before_provider_request({payload:{...payload, input:[...input,
  {type:"function_call_output", output:"Пример"}, {type:"input_image", image_url:"data:image/jpeg;base64,YWJj"}]}});
hooks.message_end({message:{role:"assistant", model:"fixture", stopReason:"stop",
  content:[{type:"text", text:"Сценарий"}], usage:{input:7, cacheRead:2, output:3, totalTokens:12}}});
""")
    receipt.update(finished=time.time(), phase="validate", outcome="ready", session_id="pi-fixture")
    tracing.finish(path, receipt)
    return generation, path


def test_context_tools_and_redaction(tmp_path, monkeypatch):
    generation, path = journal(tmp_path, monkeypatch)
    assert "private-" not in path.read_text()
    media, = Path(f"{path}.media").iterdir()
    assert media.read_bytes() == b"abc" and path.stat().st_mode & 0o077 == 0
    root, first, read, view, second = tracing.spans(path)
    for span in (first, read, view, second):
        assert span.parent_span_id == root.span_id and span.trace_id == root.trace_id
        assert next(a.value.string_value for a in span.attributes if a.key == "session.id") == generation
    assert read.name == "read" and view.name == "instagram_reference.view"
    assert "Пример" in str(read.attributes) and "1/3" in str(view.attributes)
    assert "Пример" not in str(first.attributes)
    assert all(s in str(second.attributes) for s in ("Пример", "Правила", "Сценарий"))
    assert next(a.value.int_value for a in second.attributes if a.key == "llm.token_count.prompt") == 9


def test_unavailable_phoenix_keeps_retryable_journal(tmp_path, monkeypatch):
    from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

    _, path = journal(tmp_path, monkeypatch)
    marker = path.with_suffix(".pending")
    sent = []

    class Receiver:
        def __init__(self, *args, **kwargs):
            pass

        def request(self, method, url, data, headers):
            assert method == "POST" and url == "/v1/traces"
            sent.append(ExportTraceServiceRequest.FromString(gzip.decompress(data)))

        def getresponse(self):
            if len(sent) == 1:
                raise TimeoutError
            return self

        status = 200

        def read(self):
            return b""

        def close(self):
            pass

    monkeypatch.setattr(tracing, "HTTPConnection", Receiver)

    async def stop(_):
        raise asyncio.CancelledError

    monkeypatch.setattr(asyncio, "sleep", stop)
    for expected in (True, False):
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(tracing.forward(tmp_path))
        assert marker.exists() == expected and path.exists()
    assert len(sent) == 2 and sent[0] == sent[1]
    assert len(sent[0].resource_spans[0].scope_spans[0].spans) == 5


def test_interrupted_tool_is_not_reported_as_success(tmp_path, monkeypatch):
    _, path = journal(tmp_path, monkeypatch)
    events = [json.loads(line) for line in path.read_text().splitlines()]
    events = [e for e in events if e["event"] != "tool_end" or e["id"] != "b"]
    events[-1].update(outcome="failed", error_type="TimeoutError")
    path.write_text("".join(json.dumps(e) + "\n" for e in events))
    root, _, _, view, _ = tracing.spans(path)
    assert root.status.message == "TimeoutError" and view.status.message == "Interrupted"
