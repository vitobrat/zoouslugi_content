"""Verify grouped lookup observations and conservative retry estimates offline."""

import json
import runpy
import sys
import time
from pathlib import Path

import pytest

from scripts.lookup_report import report

ddgs = pytest.importorskip("ddgs")
refs = pytest.importorskip("pi_runtime.instagram_reference")


def _read(monkeypatch, capsys, effects, *, action="web_search", group=True, query="private"):
    backends, pauses = [], []
    ticks = iter([10, 100000010, 450000010, 1100000010, 1100000020, 1100000030])

    class Index:
        def __init__(self, timeout):
            assert timeout == 8

        def text(self, phrase, **options):
            backends.append(options["backend"])
            result = effects[len(backends) - 1]
            if isinstance(result, Exception):
                raise result
            return result

    with monkeypatch.context() as patch:
        patch.setattr(sys, "argv", ["reader", action, query, "p", "{}"])
        patch.setattr(ddgs, "DDGS", Index)
        patch.setattr(time, "sleep", pauses.append)
        patch.setattr(time, "monotonic_ns", lambda: next(ticks))
        if group:
            patch.setenv("PI_IDEA_REFERENCE_GROUP", "offline")
        else:
            patch.delenv("PI_IDEA_REFERENCE_GROUP", raising=False)
        runpy.run_path(refs.__file__, run_name="__main__")
    out, err = capsys.readouterr()
    assert backends == ["auto", "duckduckgo"][:len(effects)]
    assert pauses == ([0.35] if len(effects) == 2 else [])
    assert "private" not in err and "LOOKUP1" not in out
    if not group or action == "search":
        assert err == ""
        return json.loads(out), None
    assert err.startswith("LOOKUP1 ") and err.count("\n") == 1
    return json.loads(out), json.loads(err.removeprefix("LOOKUP1 "))


@pytest.mark.parametrize("action,group", [("web_search", False), ("search", True), ("search", False)])
def test_legacy_search_has_no_side_record(monkeypatch, capsys, action, group):
    reply, _ = _read(monkeypatch, capsys, [[]], action=action, group=group)
    assert reply["results"] == []


def test_recovery_and_pre_or_post_index_failures(monkeypatch, capsys):
    url = "https://example.org/article"
    hit = {"href": url, "title": "kept"}
    reply, data = _read(monkeypatch, capsys, [refs.requests.Timeout("private"), [hit, hit]])
    assert reply["results"] == [{"url": url, "title": "kept", "snippet": ""}] and reply["attempts"] == 2
    assert data == {"calls": [[100000000, "Timeout"], [650000000, "ok"]], "pause": 350000000,
                    "filter": 10, "metadata": None, "covers": None, "rows": 2, "kept": 1,
                    "frames": 0, "outcome": "ok"}
    _, data = _read(monkeypatch, capsys, [], query=" ")
    assert data["calls"] == [] and data["outcome"] == "ValueError"
    _, data = _read(monkeypatch, capsys, [refs.RatelimitException("private")])
    assert data["calls"] == [[100000000, "RatelimitException"]] and data["pause"] is None
    _, data = _read(monkeypatch, capsys, [[{"href": url}]])
    assert data["outcome"] == "KeyError" and data["filter"] is not None and data["kept"] is None


def test_cancel_and_diagnostic_failure_do_not_replace_results(monkeypatch):
    watch = refs._LookupWatch()
    with pytest.raises(KeyboardInterrupt), watch.phase("lookup"):
        raise KeyboardInterrupt
    with monkeypatch.context() as patch:
        stream = Path(__file__).open()
        stream.close()
        patch.setattr(sys, "stderr", stream)
        watch.emit()


def _archive(root, reply, data, *, seconds=50):
    for folder in ("audit", "traces"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    key = root.name
    case = dict(count=1, mode="video", started=0, finished=seconds, brief="private-" + key)
    info = dict(id=key, attempt=key, session_id=key, reference_group=key, kind="idea", mode="video",
                started=1, finished=49, outcome="ready", instagram_reference_log="log.jsonl", trace_log="trace.jsonl")
    if "error" in reply:
        text = reply["error"] + " Используй другой источник или ранее полученные данные."
        audit = dict(status="failed", error=reply["error"], lookup=data)
    else:
        text = json.dumps(reply)
        audit = dict(status="returned", **reply, empty=not reply["results"], previews=0, lookup=data)
    tool = dict(id="call", tool="instagram_reference")
    trace = [
        dict(event="start", time=1000, **info),
        dict(event="tool_start", time=2000, args={"action": "web_search"}, **tool),
        dict(event="tool_end", time=3200, content=[dict(type="text", text=text)], audit=audit, **tool),
        dict(event="finish", time=49000, outcome="ready", session_id=key),
    ]
    log = [dict(call_id="call", session_id=key, status="started", action="web_search"),
           dict(call_id="call", session_id=key, **audit)]
    (root / "case.json").write_text(json.dumps(case))
    (root / "audit/info.json").write_text(json.dumps(info))
    (root / "audit/log.jsonl").write_text("".join(json.dumps(x) + "\n" for x in log))
    (root / "traces/trace.jsonl").write_text("".join(json.dumps(x) + "\n" for x in trace))


def test_threshold_requires_complete_matched_coverage_on_both_tasks(tmp_path, monkeypatch, capsys):
    error = refs.DDGSException("private")
    reply, data = _read(monkeypatch, capsys, [error, error])
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps([["a", "b"]]))
    _archive(tmp_path / "a", reply, data)
    root = tmp_path / "b"
    _archive(root, reply, data)
    result = report(plan)
    assert result["threshold_only"] and "private" not in json.dumps(result)
    assert result["tasks"][0]["percent"] == 2 and result["waves"][0]["max_after_ns"] == 49_000_000_000
    _archive(root, reply, data, seconds=50.000001)
    assert not report(plan)["threshold_only"]
    _archive(root, reply, data, seconds=10)
    assert report(plan)["tasks"][1]["missing"] == 1
    for second, kind in [(refs.requests.Timeout(), "different_error"), ([], "empty"),
                         ([{"href": "https://example.org/page", "title": "restored"}], "recovered"),
                         ([{}], "processing_error")]:
        _archive(root, *_read(monkeypatch, capsys, [error, second]))
        result = report(plan)
        assert not result["threshold_only"] and result["tasks"][1][kind] == 1
    _archive(root, reply, None)
    assert report(plan)["waves"][0]["slots"][1] == {"gap": "missing_timing"}
    _archive(root, reply, data)
    path = root / "audit/log.jsonl"
    path.write_text(path.read_text().replace("DDGSException", "TimeoutException", 1))
    assert not report(plan)["threshold_only"]
    _archive(root, reply, data)
    path = root / "traces/trace.jsonl"
    path.write_bytes(b"".join(path.read_bytes().splitlines(True)[:2]))
    assert report(plan)["waves"][0]["slots"][1] == {"gap": "truncated"}
    info = root / "audit/info.json"
    info.write_text(json.dumps({"outcome": "failed", "error_type": "CancelledError"}))
    assert report(plan)["waves"][0]["slots"][1] == {"gap": "stopped"}
    plan.write_text(json.dumps([["a", None], ["a", "b"]]))
    assert report(plan)["tasks"][0]["missing"] == 1
