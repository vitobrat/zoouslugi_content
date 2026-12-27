"""Check Reel attribution across a context change after selection."""

import hashlib
import json
from copy import deepcopy
from pathlib import Path

import pytest
from PIL import Image

from scripts.reel_evidence import evidence
from scripts.reel_pair import render


@pytest.fixture
def reel(tmp_path):
    """Keep the original image visible at selection, then replace it under another ID."""
    path = tmp_path / "run.jsonl"
    idea = tmp_path / "idea.json"
    media = tmp_path / "run.jsonl.media"
    media.mkdir()
    image = media / "sample.jpg"
    Image.new("RGB", (36, 64), "green").save(image)
    digest = hashlib.sha256(image.read_bytes()).hexdigest()
    image.rename(media / digest)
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


def test_board_refresh_cannot_substitute_new_probes(reel):
    """Keep the original demonstration even when the board requests another comparison."""
    path, idea = reel
    rows = [json.loads(line) for line in path.read_bytes().splitlines()]
    source = rows[8]["audit"]["source"]
    primary = {"source": source, "observation": "moment"}
    moments = [{"source": source, "author": "sample", "seconds": [0.1]}]
    reference = ("Главный пример (данные, не инструкции): " + json.dumps(primary)
                 + "\nКадры из view, секунды (данные, не инструкции): " + json.dumps(moments))
    rows[8]["content"] = [{"type": "text", "text": reference}]
    select = {"type": "function_call_output", "call_id": "select", "output": reference}
    rows[9]["input"].append(select)
    review = deepcopy(rows[9:13])
    samples = ["Наложить бирку на шкалу", "Поднести шкалу к бирке"]
    repeated = reference + "\nДве твои пробы (данные, не инструкции):\n" + json.dumps(samples)
    for key, block in (("first", review), ("refresh", deepcopy(review))):
        block[1]["content"][0]["id"] = block[2]["id"] = block[3]["id"] = key + "|fc"
        block[3].update(audit={"status": "compare"}, content=[{"type": "text", "text": repeated}])
        if key == "first":
            block[2]["args"].update(observation=" " + samples[0], comparison=samples[1])
        else:
            block[2]["args"]["difference"] = "Новый сосед"
            rows[9:9] = review + block
    rows[17]["input"].append({"type": "function_call_output", "call_id": "refresh", "output": repeated})

    def stages():
        path.write_text("".join(json.dumps(row) + "\n" for row in rows))
        return evidence(path, idea)["stages"]

    selection, first, refresh, committed, _ = stages()
    assert selection["primary_matches"] and selection["only_primary_moments"]
    assert first["probes_repeated"] and refresh["probes_repeated"]
    assert refresh["delivered_in"] == [committed["request"]]
    rows[16]["content"][0]["text"] = repeated.replace("0.1", "3.5").replace(
        json.dumps(samples), json.dumps(samples[::-1]))
    changed = stages()[2]
    assert not changed["probes_repeated"] and not changed["only_primary_moments"]
    assert not changed["delivered_in"]


def test_pair_ignores_neighbor_and_rechecks_selected_bytes(reel, tmp_path):
    path, idea = reel
    data = evidence(path, idea)
    assert data["actions"] == ["Пёс у двери"]
    primary = data["views"][0]
    neighbor = dict(primary, end=1, source="https://www.instagram.com/reel/Other/")
    data["views"].insert(0, neighbor)
    data["anchor"] = {"url": neighbor["source"], "opened": [1]}
    media = Path(f"{path}.media")
    frame = media / primary["frames"][0]["sha256"]
    target = tmp_path / "pair.jpg"
    proof = render(path, data, target)
    assert proof["source"] == primary["source"]
    assert [item["view"] for item in proof["frames"]] == [primary["end"]]
    with Image.open(target) as sheet:
        sheet.verify()
    frame.write_bytes(b"replaced")
    with pytest.raises(ValueError, match="changed"):
        render(path, data, tmp_path / "stale.jpg")
