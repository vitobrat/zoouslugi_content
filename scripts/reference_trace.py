"""Trace reference discovery and delivery up to Pi's accepted select call.

Run locally with `python scripts/reference_trace.py TRACE.jsonl`. Keep the JSON
private: it includes queries and the author's observations. Line numbers are
one-based. A request proves input delivery, not attention or audience impact.
For search by example, follow like_opened to reads[].end, then follow each
view's found to queries[].end and its one-based result rank. A profile's
hinted_by records earlier suggestions, never proof of authorship.
"""

import argparse
import hashlib
import json
import re
from pathlib import Path


SEARCH = {"profile", "search", "web_search"}
READ = {"view", "web_read", "inspect"}


def _key(url: str) -> str:
    match = re.fullmatch(r"https://(?:www\.)?instagram\.com/(?:p|reel)/([\w-]+)/?", url)
    return f"ig:{match[1]}" if match else url


def _metrics(row: dict) -> dict:
    return {field: row.get(field) for field in ("author", "media", "published", "likes", "comments", "views", "plays")}


def _verified(media: Path, image: dict) -> bool:
    digest = image.get("sha256")
    if not image.get("saved") or not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
        return False
    try:
        with (media / digest).open("rb") as file:
            return hashlib.file_digest(file, "sha256").hexdigest() == digest
    except OSError:
        return False


def _delivery(content: list, output: str | list, media: Path) -> tuple[bool, list]:
    """Compare the tool payload with the actual Responses API input."""
    texts = [part["text"] for part in content if part["type"] == "text"]
    images = [part for part in content if part["type"] == "image"]
    parts = [{"type": "input_text", "text": output}] if isinstance(output, str) else output or []
    expected = ["input_text"] + ["input_image"] * len(images)
    if [part.get("type") for part in parts] != expected:
        return False, []
    sent = [part.get("image_url") for part in parts[1:]]
    if not texts or "\n".join(texts) != parts[0].get("text"):
        return False, []
    if any(not isinstance(img, dict) or not img.get("sha256") for img in sent):
        return False, []
    if [img.get("sha256") for img in images] != [img["sha256"] for img in sent]:
        return False, []
    if len(sent) != len(texts) - 1:
        return False, []
    frames = [{"label": label, "sha256": img["sha256"], "verified": _verified(media, img)}
              for label, img in zip(texts[1:], sent)]
    return True, frames


def _events(path: Path):
    with path.open(encoding="utf-8") as file:
        for line, text in enumerate(file, 1):
            yield line, json.loads(text)


def report(path: Path) -> dict:
    """Link the accepted selection only to evidence present in its input."""
    pending, calls = {}, {}
    request, outputs = None, {}
    discoveries = {}
    media = Path(f"{path}.media")
    for line, event in _events(path):
        kind = event["event"]
        if kind in {"truncated", "capture_error"}:
            raise ValueError(f"Incomplete trace at line {line}")
        if kind == "request":
            request = line
            outputs = {}
            for item in event.get("input") or []:
                if isinstance(item, dict) and item.get("type") == "function_call_output":
                    if item["call_id"] in outputs:
                        raise ValueError(f"Ambiguous output at line {line}")
                    outputs[item["call_id"]] = item["output"]
            discoveries[line] = {key: outputs[key] for key, (_, params, _, _) in calls.items()
                                 if key in outputs and params["action"] in SEARCH | {"view"}}
        if event.get("tool") != "instagram_reference":
            continue
        if kind == "tool_start":
            pending[event["id"]] = (line, event["args"], request)
        if kind != "tool_end":
            continue
        start, args, before = pending.pop(event["id"])
        action = args["action"]
        audit = event.get("audit") or {}
        if action == "select" and audit.get("status") == "selected" and not event.get("isError"):
            if request != before:
                raise ValueError(f"Interleaved selection at line {line}")
            break
        if action in SEARCH | READ:
            key = event["id"].split("|")[0]
            if key in calls:
                raise ValueError(f"Ambiguous call ID at line {line}")
            calls[key] = (line, args, before, event)
    else:
        raise ValueError("No accepted reference selection")

    queries, reads, gaps = [], [], []
    for key, (end, params, before, result) in calls.items():
        action, value = params["action"], params["input"]
        info = result.get("audit") or {}
        row = {"end": end, "action": action, "input": value, "cached": info.get("cached", False),
               "request": before, **{k: params[k] for k in ("at", "start", "format", "region", "page") if k in params}}
        if action == "search" and params.get("like"):
            row["requested_like"] = params["like"]
        (queries if action in SEARCH else reads).append(row)
        # A sibling tool call cannot inform the choice made in the same response.
        if request is not None and before == request and end > request:
            row["status"] = "same_turn"
            continue
        if not request or end >= request or key not in outputs:
            row["status"] = "absent"
            gaps.append(end)
            continue
        if result.get("isError") or info.get("status") != "returned":
            row.update(status="failed", error=info.get("error"))
            continue
        content = result["content"]
        matched, frames = _delivery(content, outputs[key], media)
        if not matched:
            row["status"] = "changed"
            gaps.append(end)
            continue
        payload = json.loads(content[0]["text"])
        row.update(status="delivered", frames=frames)
        if not all(frame["verified"] for frame in frames):
            gaps.append(end)
        if action in SEARCH:
            fields = ("region", "page", "attempts", "queries", "peer_medians", "scope",
                      "profile", "profile_hints", "like")
            row.update({k: payload[k] for k in fields if k in payload})
            row["results"] = [
                {"url": item["url"], **_metrics(item)}
                for item in payload["results"]
            ]
            for frame in frames:
                # A failed download leaves a hole, not a renumbered result.
                match = re.fullmatch(r"Превью результата №([1-9][0-9]*)", frame["label"])
                if not match or int(match[1]) > len(row["results"]):
                    raise ValueError(f"Unknown preview position at line {end}")
                candidate = row["results"][int(match[1]) - 1]
                if "preview_sha256" in candidate:
                    raise ValueError(f"Duplicate preview at line {end}")
                candidate["preview_sha256"] = frame["sha256"]
        else:
            row.update(source=payload["source"], **_metrics(payload), total_items=payload.get("total_items"),
                       caption_chars=len(payload.get("caption") or ""),
                       excerpt_chars=len(payload.get("excerpt") or ""), replies=len(payload.get("replies") or []))

    def prior_ends(row: dict) -> set[int]:
        """Require the same tool output before the decision and at selection."""
        return {calls[key][0] for key, value in discoveries.get(row["request"], {}).items()
                if key in outputs and value == outputs[key]}

    for query in queries:
        if query["status"] != "delivered":
            continue
        prior = prior_ends(query)
        if query.get("profile"):
            query["hinted_by"] = [q["end"] for q in queries if q["end"] in prior
                                  and query["profile"] in q.get("profile_hints", [])]
        if "requested_like" in query or query.get("like"):
            like = query.get("like")
            query["like_opened"] = [
                r["end"] for r in reads
                if r["end"] in prior and r["end"] not in gaps and r["action"] == "view"
                and like and like == query.get("requested_like") == r.get("source") == r["input"]
                and r["media"] == "video" and any(" с из " in frame["label"] for frame in r["frames"])
            ]
            if not query["like_opened"] and query["end"] not in gaps:
                gaps.append(query["end"])

    for read in reads:
        if read["status"] != "delivered":
            continue
        prior = prior_ends(read)
        read["found"] = [{"query_end": q["end"], "rank": rank} for q in queries if q["end"] in prior
                         for rank, candidate in enumerate(q.get("results", []), 1)
                         if _key(candidate["url"]) == _key(read["input"])]

    def evidence_for(url: str) -> dict:
        opened = [r for r in reads if r.get("source") == url and (
            (r["action"] == "view" and r["frames"]) or (r["action"] == "web_read" and r["excerpt_chars"]))]
        # A later read via a different URL cannot explain the first discovery.
        found = opened[0]["found"] if opened else []
        return {"source": url, "found": found, "opened": [r["end"] for r in opened]}

    chosen = [{**evidence_for(item["source"]), "roles": item["roles"], "observation": item["observation"]}
              for item in [audit, *audit.get("supporting", [])]]
    return {"trace": path.name, "request": request, "select": start, "gaps": sorted(gaps),
            "queries": queries, "reads": reads, "chosen": chosen, "comparison": audit["comparison"],
            "ads": [evidence_for(item["source"]) for item in audit.get("ads", [])]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    evidence = report(parser.parse_args().trace)
    print(json.dumps(evidence, ensure_ascii=False, indent=2))
    if evidence["gaps"] or any(not item["opened"] for item in evidence["chosen"] + evidence["ads"]):
        raise SystemExit(1)
