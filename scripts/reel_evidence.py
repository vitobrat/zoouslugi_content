"""Print private Reel attribution without changing a job or its export.

Run `python -m scripts.reel_evidence TRACE.jsonl IDEA.json [--anchor URL]`.
Only explicit screen lines are extracted. Check multi-line text against the
script before sharing. A null line means unknown. An empty anchor.opened
means the requested example was not verified as video in this trace.
Request numbers show delivery, not whether the writer used or copied a frame.
"""

import argparse
import json
import re
from pathlib import Path

from scripts.reference_trace import report
from workbench.infrastructure.pi_instructions import parse_result


def _post(url: str) -> str:
    match = re.fullmatch(r"https://(?:www\.)?instagram\.com/(?:[\w.]+/)?(?:reel|p)/([\w-]+)/?", url)
    if not match:
        raise ValueError("Expected an Instagram post URL")
    return match[1]


def _outputs(event: dict) -> dict:
    result = {}
    for item in event["input"]:
        if isinstance(item, dict) and item.get("type") == "function_call_output":
            key = item["call_id"]
            if key in result:
                raise ValueError("Ambiguous call ID")
            result[key] = item["output"]
    return result


def _timeline(path: Path, data: dict, ends: set[int], saved: dict) -> tuple[list, dict, list]:
    """Track previously verified views through each concept and the final reply."""
    events, calls, baseline, seen = [], {}, {}, {end: [] for end in ends}
    request, response, finish = None, None, None
    with path.open("rb") as stream:
        for line, raw in enumerate(stream, 1):
            event = json.loads(raw)
            kind = event["event"]
            if kind in {"truncated", "capture_error"}:
                raise ValueError(f"Incomplete trace at {line}")
            if line == 1 and (event.get("kind"), event.get("mode")) != ("idea", "video"):
                raise ValueError("Expected a Reel idea trace")
            if line in ends:
                calls[line] = event["id"].partition("|")[0]
            if kind == "request":
                request = line
                outputs = _outputs(event)
                if request == data["request"]:
                    if set(calls) != ends or len(set(calls.values())) != len(ends):
                        raise ValueError("Ambiguous read evidence")
                    baseline = {end: outputs[key] for end, key in calls.items()}
                for end, original in baseline.items():
                    if outputs.get(calls[end]) == original:
                        seen[end].append(request)
            if kind == "response":
                response = (line, request, event)
            if kind == "tool_start" and event["tool"] == "instagram_reference":
                action = event["args"]["action"]
                if line == data["select"] or (line > data["select"] and action == "concept"):
                    if response is None or response[1] != request:
                        raise ValueError(f"No response to current request at {line}")
                    answer, before, reply = response
                    if not any(part.get("type") == "toolCall" and part["id"] == event["id"]
                               for part in reply["content"]):
                        raise ValueError(f"Unmatched author call at {line}")
                    events.append({"action": action, "request": before, "response": answer, "start": line})
            if kind == "finish":
                finish = event
    if not finish or finish.get("outcome") != "ready" or finish.get("session_id") != saved["session_id"]:
        raise ValueError("Expected the saved idea from this completed attempt")
    if not events or events[0]["request"] != data["request"] or events[0]["action"] != "select":
        raise ValueError("Missing selected request")
    answer, before, reply = response
    if reply.get("stopReason") != "stop" or before <= events[-1]["start"]:
        raise ValueError("Missing final author response")
    events.append({"action": "final", "request": before, "response": answer})
    text = "".join(part["text"] for part in reply["content"] if part["type"] == "text")
    parsed = parse_result(text, path.parent, "idea", "video")
    if any(parsed[k] != saved[k] for k in ("title", "description", "steps")):
        raise ValueError("Saved script differs from the final response")
    if parsed.get("adaptation") != saved["original_reference"].get("adaptation"):
        raise ValueError("Saved adaptation differs from the final response")
    fence = re.fullmatch(r"```(?:json)?\s*\n(.*?)\n```", text.strip(), re.S | re.I)
    raw_steps = json.loads(fence[1] if fence else text)["steps"]
    return events, seen, raw_steps


def _screen(steps: list[dict]) -> list[dict]:
    """Extract only marked literals, never infer speech from the sound field."""
    rows = []
    for step in steps:
        visual = step["visual"].strip()
        marker = "\nНа экране: "
        copy = visual.partition(marker)[2] if visual.count(marker) == 1 else None
        rows.append({"seconds": step["seconds"], "marked_text": copy or None})
    return rows


def evidence(trace: Path, idea: Path, anchor: str | None = None) -> dict:
    """Connect the public benchmark and chosen sources to the stored Reel."""
    data = report(trace)
    if data["gaps"] or not data["chosen"] or any(not item["opened"] for item in data["chosen"]):
        raise ValueError("Missing or altered pre-selection evidence")
    saved = json.loads(idea.read_bytes())
    ref = saved["original_reference"]
    if ref["comparison"] != data["comparison"]:
        raise ValueError("Saved comparison differs from the accepted selection")
    selected = [ref, *ref.get("supporting", [])]
    for source, stored in zip(data["chosen"], selected, strict=True):
        if any(source[k] != stored[k] for k in ("source", "roles", "observation")):
            raise ValueError("Saved references differ from the accepted selection")
    anchor_views = []
    if anchor:
        code = _post(anchor)
        anchor_views = [v["end"] for v in data["reads"] if v["action"] == "view"
                        and v["status"] == "delivered" and v["media"] == "video"
                        and any(re.fullmatch(r"1/1 \d+(?:\.\d+)? с из \d+(?:\.\d+)? с", frame["label"])
                                for frame in v["frames"])
                        and _post(v["source"]) == code]
    ends = set(anchor_views)
    for source in data["chosen"]:
        ends.update(source["opened"])
    stages, seen, steps = _timeline(trace, data, ends, saved)
    views = []
    for row in data["reads"]:
        end = row["end"]
        if end not in ends:
            continue
        views.append({"end": end, "source": row["source"], "author": row.get("author"),
                      "frames": row["frames"], "unchanged_in": [
                          stage["request"] for stage in stages if stage["request"] in seen[end]]})
    return {
        "anchor": {"url": anchor, "opened": anchor_views} if anchor else None,
        "chosen": data["chosen"], "views": views, "stages": stages,
        "author_claim": ref.get("adaptation"), "script_only": _screen(steps),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("idea", type=Path)
    parser.add_argument("--anchor")
    args = parser.parse_args()
    print(json.dumps(evidence(args.trace, args.idea, args.anchor), ensure_ascii=False, indent=2))
