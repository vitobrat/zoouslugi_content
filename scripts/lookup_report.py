"""Estimate retry time from complete, private two-task observation waves.

Run with a JSON array of planned [task_one_dir, task_two_dir] rows. Paths
are relative to the plan. Use null for an absent position. Never emit inputs.
"""

import json
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

SEARCH = {"search", "web_search"}
RETRY = {"DDGSException", "TimeoutException", "Timeout", "ReadTimeout", "ConnectTimeout"}
ERRORS = RETRY | {"RatelimitException", "ValueError", "KeyError", "TypeError", "OSError"}
PHASES = ("filter", "metadata", "covers")


class _Gap(ValueError):
    """Mark a position unusable without exposing its contents."""


def _require(condition, code="inconsistent"):
    if not condition:
        raise _Gap(code)


def _duration(value):
    _require(type(value) is int and 0 <= value <= 65_000_000_000, "invalid_time")
    return value


def _classify(action, end, totals):
    """Reconcile the observed phases with the result actually sent to Pi."""
    audit = end["audit"]
    data = audit.get("lookup")
    _require(isinstance(data, dict), "missing_timing")
    calls = data["calls"]
    _require(isinstance(calls, list) and len(calls) <= 2 and not end.get("isError"))
    elapsed = 0
    for ns, code in calls:
        _require(code in ERRORS | {"ok"}, "unknown_code")
        elapsed += _duration(ns)
    outcome = data["outcome"]
    _require(outcome in ERRORS | {"ok"}, "unknown_code")
    second = len(calls) == 2
    if second:
        _require(calls[0][1] in RETRY)
        elapsed += _duration(data["pause"])
        _require(data["pause"] >= 350_000_000)
    else:
        _require(data["pause"] is None and (not calls or calls[0][1] not in RETRY))
    for phase in PHASES:
        if data[phase] is not None:
            elapsed += _duration(data[phase])
    _require(elapsed <= 65_000_000_000, "over_budget")
    text = end["content"][0]["text"]
    if outcome == "ok":
        reply = json.loads(text)
        _require(calls and calls[-1][1] == "ok" and audit["status"] == "returned")
        _require(reply["attempts"] == len(calls))
        _require(all(audit[k] == reply[k] for k in ("results", "region", "page", "attempts")))
        _require(all(type(data[k]) is int for k in ("rows", "kept", "frames")))
        _require(0 <= data["frames"] <= data["kept"] <= min(6, data["rows"]) and data["rows"] <= 10)
        _require(data["kept"] == len(reply["results"]) and audit["empty"] is (not data["kept"]))
        _require(data["frames"] == audit["previews"] == sum(x["type"] == "image" for x in end["content"]))
        _require(data["filter"] is not None)
        _require(all((data[k] is not None) == (action == "search") for k in PHASES[1:]))
        _require(action == "search" or data["frames"] == 0)
        kind = "recovered" if data["kept"] else "empty"
    else:
        error = f"Референс недоступен ({outcome})."
        _require(audit["status"] == "failed" and audit["error"] == error and len(end["content"]) == 1)
        _require(text == error + " Используй другой источник или ранее полученные данные.")
        if calls and calls[-1][1] == "ok":
            _require(data["filter"] is not None)
            kind = "processing_error"
        else:
            _require(all(data[k] is None for k in (*PHASES, "rows", "kept", "frames")))
            _require(outcome == (calls[-1][1] if calls else "ValueError"))
            kind = "same_error" if second and calls[0][1] == outcome else "different_error"
    if calls:
        totals["auto_ns"] += calls[0][0]
    for phase in PHASES:
        if data[phase] is not None:
            totals[phase + "_ns"] += data[phase]
    if second:
        totals["pause_ns"] += data["pause"]
        totals["second_ns"] += calls[1][0]
        if kind == "same_error":
            totals["reserve_ns"] += data["pause"] + calls[1][0]
        else:
            totals["differences"] += 1
        totals[kind] += 1
    else:
        totals[kind if kind == "processing_error" else "single" if calls else "before_index"] += 1
    return elapsed


def _events(path):
    with path.open("rb") as stream:
        for line in stream:
            yield json.loads(line)


def _position(root, totals, seen):
    """Require one finished attempt and join both journals by tool call ID."""
    case = json.loads((root / "case.json").read_bytes(), parse_float=Decimal)
    wall = round((case["finished"] - case["started"]) * 1_000_000)
    _require(wall > 0 and case["brief"].strip() and case["count"] == 1)
    receipt, = (root / "audit").glob("*.json")
    log, = (root / "audit").glob("*.jsonl")
    trace, = (root / "traces").glob("*.jsonl")
    info = json.loads(receipt.read_bytes(), parse_float=Decimal)
    _require(info.get("error_type") != "CancelledError", "stopped")
    _require(info.get("outcome") == "ready", "not_ready")
    _require(info["kind"] == "idea" and info["mode"] == case["mode"] in {"video", "carousel"})
    _require(case["started"] <= info["started"] <= info["finished"] <= case["finished"])
    _require(log.name == info["instagram_reference_log"] and trace.name == info["trace_log"])
    for field in ("attempt", "session_id", "reference_group"):
        key = (field, info[field])
        _require(info[field] and key not in seen, "reused_identity")
        seen.add(key)
    journal = iter(_events(log))
    events = iter(_events(trace))
    header = next(events)
    _require(header["event"] == "start" and all(header[k] == info[k] for k in ("id", "attempt", "kind", "mode")))
    _require(header["time"] == int(float(info["started"]) * 1000))
    pending = {}
    ids = set()
    previous = header["time"]
    finished = int(float(info["finished"]) * 1000)
    for event in events:
        name = event["event"]
        _require(name not in {"capture_error", "truncated"}, "truncated")
        _require(name != "start")
        if name == "finish":
            _require(event["time"] == finished and event["session_id"] == info["session_id"])
            _require(event["outcome"] == "ready" and next(events, None) is None)
            break
        if name not in {"tool_start", "tool_end"} or event["tool"] != "instagram_reference":
            continue
        row = next(journal)
        key = event["id"]
        _require(row["call_id"] == key and row["session_id"] == info["session_id"])
        if name == "tool_start":
            _require(key not in ids and row["status"] == "started" and row["action"] == event["args"]["action"])
            pending[key] = row["action"], event["time"]
            ids.add(key)
            continue
        action, start = pending.pop(key)
        if action in SEARCH:
            actual = {k: v for k, v in row.items() if k not in {"call_id", "session_id", "time"}}
            _require(actual == event["audit"])
            elapsed = _classify(action, event, totals)
            _require(previous <= start <= event["time"] <= finished)
            _require(elapsed <= (event["time"] - start + 1) * 1_000_000)
            previous = event["time"]
            totals[action] += 1
    else:
        raise _Gap("truncated")
    _require(not pending and next(journal, None) is None, "incomplete_log")
    _require(totals["search"] + totals["web_search"] > 0, "no_search")
    return (case["brief"], case["mode"]), wall


def report(plan: Path) -> dict:
    """Summarize every planned slot, never counting missing time as zero."""
    waves = json.loads(plan.read_bytes())
    _require(isinstance(waves, list) and waves)
    tasks = [Counter(reserve_ns=0, wall_us=0, missing=0, differences=0) for _ in range(2)]
    briefs = [set(), set()]
    seen = set()
    positions = []
    for wave in waves:
        _require(isinstance(wave, list) and len(wave) == 2)
        pair = []
        for index, entry in enumerate(wave):
            counts = Counter()
            try:
                _require(isinstance(entry, str) and entry, "absent")
                brief, wall = _position(plan.parent / entry, counts, seen)
                _require(counts["reserve_ns"] <= wall * 1000)
            except (OSError, ValueError, KeyError, TypeError, IndexError, StopIteration, AttributeError, ArithmeticError) as exc:
                tasks[index]["missing"] += 1
                pair.append({"gap": str(exc) if isinstance(exc, _Gap) else "unreadable"})
                continue
            briefs[index].add(brief)
            counts["wall_us"] = wall
            counts["over_30m"] = int(wall > 1_800_000_000)
            tasks[index].update(counts)
            pair.append(dict(counts))
        complete = all("gap" not in x for x in pair)
        positions.append({
            "slots": pair,
            "max_us": max(x["wall_us"] for x in pair) if complete else None,
            "max_after_ns": max(x["wall_us"] * 1000 - x.get("reserve_ns", 0) for x in pair) if complete else None,
        })
    distinct = all(len(b) == 1 for b in briefs) and len({text for col in briefs for text, _ in col}) == 2
    for task in tasks:
        wall_ns = task["wall_us"] * 1000
        valid = distinct and not task["missing"] and wall_ns > 0
        task["percent"] = round(100 * task["reserve_ns"] / wall_ns, 5) if valid else None
        task["meets_threshold"] = valid and not task["differences"] and not task["over_30m"] and 50 * task["reserve_ns"] >= wall_ns
    return {"waves": positions, "tasks": tasks,
            "threshold_only": all(t["meets_threshold"] for t in tasks)}


if __name__ == "__main__":
    print(json.dumps(report(Path(sys.argv[1])), indent=2))
