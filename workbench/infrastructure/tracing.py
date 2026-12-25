"""Keep a private per-attempt journal and forward completed traces via OTLP/HTTP."""

import asyncio
import gzip
import hashlib
import json
import logging
import os
from http.client import HTTPConnection
from pathlib import Path

from pi_runtime.provider_error import describe

LOG = logging.getLogger(__name__)


def begin(root: Path, receipt: dict, job: dict) -> Path | None:
    """Create the journal before launching Pi, independently of the audit receipt."""
    if os.getenv("PI_TRACING") != "1":
        return None
    try:
        directory = root / "traces"
        directory.mkdir(mode=0o700, exist_ok=True)
        path = directory / f"{receipt['id']}-{receipt['attempt']}.jsonl"
        header = {k: receipt[k] for k in ("id", "attempt", "kind", "mode", "slot", "model", "thinking")}
        header.update({k: job.get(k) for k in ("generation_id", "idea_id", "creative_id", "batch_id")})
        header.update(event="start", time=int(receipt["started"] * 1000))
        path.touch(mode=0o600, exist_ok=False)
        path.write_text(json.dumps(header) + "\n")
        receipt.update(trace_log=path.name, trace_id=receipt["attempt"], generation_id=header["generation_id"])
        return path
    except Exception:
        LOG.warning("Could not start trace for %s", receipt["id"])
        return None


def finish(path: Path | None, receipt: dict) -> None:
    """Publish a marker only after Pi and its file writer have stopped."""
    if path is None:
        return
    try:
        end = {k: receipt.get(k) for k in ("session_id", "outcome", "error_type", "phase", "turns_confirmed",
                                          "rpc", "draft_saved", "restored_from")}
        if receipt.get("provider_error"):
            end["provider_error"] = receipt["provider_error"]
        end.update(event="finish", time=int(receipt["finished"] * 1000))
        with path.open("a+b") as out:
            # A stopped Pi writer may have left a fragment, even mid-UTF-8.
            if out.tell():
                out.seek(-1, os.SEEK_END)
                if out.read(1) != b"\n":
                    out.write(b"\n")
            out.write((json.dumps(end) + "\n").encode())
        path.with_suffix(".pending").touch(mode=0o600)
    except Exception:
        LOG.warning("Could not finish trace %s", path.name)


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _span_id(key: str) -> bytes:
    return hashlib.sha256(key.encode()).digest()[:8]


def _attribute(target, key, value):
    attr = target.attributes.add(key=key)
    if isinstance(value, int):
        attr.value.int_value = value
    else:
        attr.value.string_value = value


def spans(path: Path):
    """Map one attempt to an OpenInference agent, LLM requests and tool calls."""
    from opentelemetry.proto.trace.v1.trace_pb2 import Span, Status

    with path.open("rb") as stream:
        header = json.loads(next(stream))
        pending = {}
        exchanges = []
        requests = 0
        prompt = answer = end = None
        incomplete = False
        torn = False

        def check_media(item):
            nonlocal incomplete
            if item.get("saved") is False and "sha256" in item and "size" in item:
                incomplete = True
            return item

        for line in stream:
            try:
                event = json.loads(line, object_hook=check_media) if b"\"saved\"" in line else json.loads(line)
            except (json.JSONDecodeError, UnicodeDecodeError):
                # Never pair requests and responses across a corrupt record.
                torn = incomplete = True
                continue
            kind = event["event"]
            if torn and kind not in {"capture_error", "finish"}:
                raise ValueError("Corrupt trace before end of attempt")
            if kind in {"prompt", "request"}:
                # A failed repair must not expose the rejected draft as final.
                answer = None
            if kind == "prompt" and prompt is None:
                prompt = event["prompt"]
            elif kind in {"truncated", "capture_error"}:
                incomplete = True
            elif kind == "request":
                if "model" in pending:
                    incomplete = True
                requests += 1
                pending["model"] = event
                exchanges.append((event, None))
                event["_index"] = len(exchanges) - 1
                event["_number"] = requests
            elif kind == "http" and "model" in pending:
                pending["model"].setdefault("_http", []).append(event["status"])
            elif kind == "tool_start":
                pending[event["id"]] = event
                exchanges.append((event, None))
                event["_index"] = len(exchanges) - 1
            elif kind in {"response", "tool_end"}:
                start = pending.pop("model" if kind == "response" else event["id"], None)
                if start is None:
                    incomplete = True
                else:
                    exchanges[start["_index"]] = (start, event)
                if kind == "response" and event.get("stopReason") == "stop":
                    answer = "".join(b["text"] for b in event["content"] if b.get("type") == "text")
            elif kind == "finish":
                end = event
        if end is None:
            raise ValueError("Incomplete attempt")

    trace_id = bytes.fromhex(header["attempt"])
    root = _span_id(header["attempt"])
    metadata = {k: v for k, v in header.items() if k not in {"time", "event"} and v is not None}
    metadata["pi_session"] = end["session_id"]

    def make(name, category, start, stop, data, result, error, attrs, extra):
        agent = category == "AGENT"
        span = Span(name=name, trace_id=trace_id, span_id=root if agent else _span_id(f"{header['attempt']}:{start['_index']}"),
                    parent_span_id=b"" if agent else root, kind=Span.SPAN_KIND_INTERNAL,
                    start_time_unix_nano=start["time"] * 1_000_000,
                    end_time_unix_nano=max(start["time"], stop["time"]) * 1_000_000)
        span.status.code = Status.STATUS_CODE_ERROR if error else Status.STATUS_CODE_OK
        span.status.message = error or ""
        fields = {"openinference.span.kind": category, "session.id": header["generation_id"] or header["id"],
                  "metadata": _json({**metadata, **extra}), **attrs}
        for key, value in (("input", data), ("output", result)):
            if value is not None:
                fields[key + ".value"] = value if isinstance(value, str) else _json(value)
                fields[key + ".mime_type"] = "text/plain" if isinstance(value, str) else "application/json"
        for key, value in fields.items():
            _attribute(span, key, value)
        return span

    diagnostic = end.get("provider_error")
    failure = describe(diagnostic) if diagnostic else end["error_type"]
    yield make(f"{header['kind']} #{header['slot']}", "AGENT", header, end, prompt, answer,
               failure or (end["outcome"] if end["outcome"] != "ready" else ""), {},
               {"phase": end["phase"], "outcome": end["outcome"], "requests": requests,
                **({"provider_error": diagnostic} if diagnostic else {}),
                "rpc": end.get("rpc"), "draft_saved": end.get("draft_saved"), "restored_from": end.get("restored_from"),
                "incomplete": incomplete or bool(pending) or not requests})
    for start, response in exchanges:
        result = response or {}
        error = "" if response else "Interrupted"
        if start["event"] == "request":
            name = result.get("model") or start.get("model") or header["model"]
            attrs = {"llm.model_name": name, "llm.provider": result.get("provider", "openai-codex")}
            usage = result.get("usage") or {}
            if usage:
                attrs["llm.token_count.prompt"] = sum(usage.get(k, 0) for k in ("input", "cacheRead", "cacheWrite"))
                for key, field in (("output", "completion"), ("totalTokens", "total")):
                    if key in usage:
                        attrs["llm.token_count." + field] = usage[key]
            reason = result.get("stopReason")
            details = {"stop": reason, "usage": usage, "http": start.get("_http", [])}
            if reason in {"error", "aborted", "length"}:
                error = reason
                if diagnostic and diagnostic.get("request") == start["_number"] and diagnostic.get("stop") == reason:
                    error = failure
                    details["provider_error"] = diagnostic
            data = {k: v for k, v in start.items() if not k.startswith("_") and k not in {"time", "event"}}
            yield make(f"{name} · {start['_number']}", "LLM", start, response or end, data,
                       result.get("content"), error, attrs, details)
        else:
            tool = start["tool"]
            audit = result.get("audit") or {}
            if result.get("isError") or audit.get("status") == "failed":
                error = "Tool failed"
            action = start["args"].get("action") if tool == "instagram_reference" else None
            yield make(f"{tool}.{action}" if action else tool, "TOOL", start, response or end, start["args"],
                       result.get("content"), error, {"tool.name": tool}, {"call_id": start["id"], "audit": audit})


def export(path: Path, project: str = "pi-studio") -> None:
    """Send stable span IDs to the local Phoenix service without redirects or proxies."""
    from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest, ExportTraceServiceResponse

    request = ExportTraceServiceRequest()
    resource = request.resource_spans.add()
    _attribute(resource.resource, "openinference.project.name", project)
    _attribute(resource.resource, "service.name", "pi-studio")
    scope = resource.scope_spans.add()
    scope.scope.name = "pi-studio"
    conn = HTTPConnection("phoenix", 6006, timeout=5)

    def send():
        conn.request("POST", "/v1/traces", gzip.compress(request.SerializeToString(), compresslevel=1),
                     {"Content-Type": "application/x-protobuf", "Content-Encoding": "gzip"})
        response = conn.getresponse()
        body = response.read()
        if response.status != 200 or ExportTraceServiceResponse.FromString(body).partial_success.rejected_spans:
            raise OSError("Phoenix rejected spans")
        del scope.spans[:]

    try:
        for span in spans(path):
            scope.spans.append(span)
            if request.ByteSize() >= 1_000_000:
                send()
        if scope.spans:
            send()
    finally:
        conn.close()


async def forward(root: Path) -> None:
    """Retry telemetry independently of the worker's authoring queue."""
    while True:
        delay = 2
        try:
            for marker in (root / "traces").glob("*.pending"):
                try:
                    await asyncio.to_thread(export, marker.with_suffix(".jsonl"))
                    marker.unlink()
                except Exception as error:
                    LOG.warning("Trace %s pending: %s", marker.stem, type(error).__name__)
                    delay = 30
        except OSError:
            delay = 30
        await asyncio.sleep(delay)
