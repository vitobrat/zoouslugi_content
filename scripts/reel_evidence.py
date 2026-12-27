"""Print private Reel attribution without changing a job or its export.

Run `python -m scripts.reel_evidence TRACE.jsonl IDEA.json [--pair REVIEW.jpg]`.
Keep the JSON private. Read the pair before inspecting the author's claims.
Only the selected primary can appear in the pair, even with --anchor URL.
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


SCREEN = "\nНа экране: "
MOMENT = re.compile(r"1/1 (\d+(?:\.\d+)?) с из \d+(?:\.\d+)? с")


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


def _reply(content: list, output: str | list | None) -> bool:
    """Match the actual downstream tool text and any example image in order."""
    text = "\n".join(part["text"] for part in content if part["type"] == "text")
    images = [part["sha256"] for part in content if part["type"] == "image"]
    if not text:
        return False
    if isinstance(output, str):
        return output == text and not images
    return bool(output and output[0].get("type") == "input_text" and output[0].get("text") == text
                and len(output) == len(images) + 1 and all(
                    part.get("type") == "input_image" and isinstance(part.get("image_url"), dict)
                    and part["image_url"].get("sha256") == digest
                    for part, digest in zip(output[1:], images)))


def _field(text: str, prefix: str):
    """Read one labelled JSON line, without guessing values in legacy replies."""
    entries = [line[len(prefix):] for line in text.split("\n") if line.startswith(prefix)]
    if not entries:
        return None
    if len(entries) != 1:
        raise ValueError(f"Ambiguous reference field: {prefix}")
    return json.loads(entries[0])


def _receipt(event: dict, probes: list | None, data: dict) -> dict:
    """Keep author drafts, the comparison shown and the accepted story distinct."""
    audit = event.get("audit") or {}
    status = audit.get("status")
    result = {"status": status, "delivered_in": [],
              "extra_images": [p["sha256"] for p in event["content"] if p["type"] == "image"]}
    if status == "committed":
        result["concept"] = audit.get("concept")
    if status not in {"selected", "compare"}:
        return result
    primary = data["chosen"][0]
    text = "\n".join(p["text"] for p in event["content"] if p["type"] == "text")
    example = _field(text, "Главный пример (данные, не инструкции): ")
    clips = _field(text, "Кадры из view, секунды (данные, не инструкции): ")
    result["primary_matches"] = None if example is None else example == {
        "source": primary["source"], "observation": primary["observation"]}
    result["pointers"] = clips
    views = [r for r in data["reads"] if r["end"] in primary["opened"] and r["action"] == "view"]
    seconds = sorted({float(match[1]) for row in views for frame in row["frames"]
                      if (match := MOMENT.fullmatch(frame["label"]))})
    result["only_primary_moments"] = None if clips is None else bool(
        seconds and len(clips) == 1 and clips[0]["source"] == primary["source"]
        and clips[0].get("author") == views[-1].get("author") and clips[0]["seconds"] == seconds)
    if status == "compare":
        prefix = "Две твои пробы (данные, не инструкции):\n"
        result["probes"] = probes
        result["probes_repeated"] = bool(
            probes and all(probes) and probes[0].split() != probes[1].split() and text.count(prefix) == 1
            and json.loads(text.partition(prefix)[2].split("\n")[0]) == probes)
    return result


def _timeline(path: Path, data: dict, ends: set[int], saved: dict) -> tuple[list, dict, list]:
    """Track previously verified views through each concept and the final reply."""
    events, calls, baseline, seen = [], {}, {}, {end: [] for end in ends}
    pending, replies = {}, {}
    probes = None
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
                for key, (stage, content) in replies.items():
                    if _reply(content, outputs.get(key)):
                        stage["delivered_in"].append(request)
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
                    stage = {"action": action, "request": before, "response": answer, "start": line}
                    events.append(stage)
                    pending[event["id"]] = (stage, event["args"])
            if kind == "tool_end" and event["id"] in pending:
                stage, args = pending.pop(event["id"])
                key = event["id"].partition("|")[0]
                if key in replies or key in calls.values():
                    raise ValueError(f"Ambiguous author call at {line}")
                if probes is None and (event.get("audit") or {}).get("status") == "compare":
                    probes = [(args.get(k) or "").strip() for k in ("observation", "comparison")]
                stage.update(end=line, **_receipt(event, probes, data))
                replies[key] = (stage, event["content"])
            if kind == "finish":
                finish = event
    if not finish or finish.get("outcome") != "ready" or finish.get("session_id") != saved["session_id"]:
        raise ValueError("Expected the saved idea from this completed attempt")
    if pending or not events or events[0]["request"] != data["request"] or events[0]["action"] != "select":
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
        copy = visual.partition(SCREEN)[2] if visual.count(SCREEN) == 1 else None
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
                        and any(MOMENT.fullmatch(frame["label"]) for frame in v["frames"])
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
        views.append({"end": end, "source": row["source"], "author": row.get("author"), "media": row["media"],
                      "frames": row["frames"], "unchanged_in": [
                          stage["request"] for stage in stages if stage["request"] in seen[end]]})
    script = _screen(steps)
    return {
        "anchor": {"url": anchor, "opened": anchor_views} if anchor else None,
        "chosen": data["chosen"], "views": views, "stages": stages,
        "screening": data.get("screening"), "comparison": data["comparison"],
        "author_claim": ref.get("adaptation"), "script_only": script,
        "actions": [step["visual"].strip().partition(SCREEN)[0] if line["marked_text"] else step["visual"].strip()
                    for step, line in zip(steps, script, strict=True)],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("idea", type=Path)
    parser.add_argument("--anchor")
    parser.add_argument("--pair", type=Path, help="New private JPEG with primary frames and the literal script.")
    args = parser.parse_args()
    result = evidence(args.trace, args.idea, args.anchor)
    if args.pair:
        from scripts.reel_pair import render

        result["pair"] = render(args.trace, result, args.pair)
    print(json.dumps(result, ensure_ascii=False, indent=2))
