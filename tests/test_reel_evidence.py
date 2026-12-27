"""Check Reel attribution across a context change after selection."""

import hashlib
import json

import pytest

from scripts.reel_evidence import evidence


@pytest.fixture
def reel(tmp_path):
    """Keep the original image visible at selection, then replace it under another ID."""
    path = tmp_path / "run.jsonl"
    idea = tmp_path / "idea.json"
    media = tmp_path / "run.jsonl.media"
    media.mkdir()
    digest = hashlib.sha256(b"frame").hexdigest()
    (media / digest).write_bytes(b"frame")
    frame = {"sha256": digest, "saved": True}
    url = "https://www.instagram.com/p/Ref/"
    body = json.dumps({"source": url, "media": "video", "author": "sample"})
    label = "1/1 0.1 с из 8 с"
    view = [{"type": "text", "text": body}, {"type": "text", "text": label}, {"type": "image", **frame}]
    sent = [{"type": "input_text", "text": body + "\n" + label}, {"type": "input_image", "image_url": frame}]
    ref = {"source": url, "observation": "moment", "comparison": "contrast", "roles": ["story"]}
    visual = "Пёс у двери\nНа экране: Уже?\nСейчас?"
    sound = "Шаги\nНа экране: не надпись"
    raw = {"title": "test", "description": "draft", "steps": [{"visual": visual, "sound": sound, "seconds": 2}]}
    saved = {**raw, "steps": [f"2 с. {visual}\nЗвук: {sound}"], "session_id": "id", "original_reference": ref}
    idea.write_text(json.dumps(saved))

    def request(key):
        return {"event": "request", "input": [{"type": "function_call_output", "call_id": key, "output": sent}]}

    def call(action, content, status, **audit):
        fields = {"tool": "instagram_reference", "id": action + "|fc"}
        return [
            {"event": "response", "content": [{"type": "toolCall", **fields}]},
            {"event": "tool_start", **fields, "args": {"action": action, "input": url}},
            {"event": "tool_end", **fields, "content": content, "audit": {"status": status, **audit}},
        ]

    events = [
        {"event": "start", "kind": "idea", "mode": "video"},
        {"event": "request", "input": []}, *call("view", view, "returned"),
        request("view"), *call("select", [], "selected", **ref),
        request("view"), *call("concept", [], "committed"),
        request("other"),
        {"event": "response", "content": [{"type": "text", "text": json.dumps(raw)}], "stopReason": "stop"},
        {"event": "finish", "outcome": "ready", "session_id": "id"},
    ]
    path.write_text("".join(json.dumps(event) + "\n" for event in events))
    return path, idea


def test_linked_inputs_only(reel):
    result = evidence(*reel, "https://www.instagram.com/sample/reel/Ref/")
    assert result["anchor"]["opened"] == [5]
    assert result["views"][0]["unchanged_in"] == [6, 10]
    assert result["stages"][-1]["request"] == 14
    assert result["script_only"] == [{"seconds": 2, "marked_text": "Уже?\nСейчас?"}]
    assert evidence(*reel, "https://www.instagram.com/reel/Other/")["anchor"]["opened"] == []


@pytest.mark.parametrize("field", ["steps", "source", "comparison"])
def test_rejects_mismatched_snapshot(reel, field):
    path, idea = reel
    saved = json.loads(idea.read_bytes())
    if field == "steps":
        saved["steps"][0] += "!"
    else:
        saved["original_reference"][field] = "changed"
    idea.write_text(json.dumps(saved))
    with pytest.raises(ValueError, match="Saved"):
        evidence(path, idea)
