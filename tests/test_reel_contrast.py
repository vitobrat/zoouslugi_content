"""Verify the reviewer boundary independently of the trace parser."""

import hashlib
import json

import pytest
from PIL import Image, ImageDraw

from scripts import reel_contrast


@pytest.fixture
def comparison(tmp_path, monkeypatch):
    """Provide an explanation with two sampled videos and a credited helper."""
    trace = tmp_path / "run.jsonl"
    media = tmp_path / "run.jsonl.media"
    media.mkdir()
    idea = tmp_path / "idea.json"
    idea.write_text(json.dumps({
        "title": "Секретный заголовок", "description": "Секретное описание",
        "steps": ["3 с. Линейка у края сумки.\nНа экране: Высота\nот дна\nЗвук: Секретная речь"],
    }))

    def frame(second, color):
        file = tmp_path / "sample.png"
        Image.new("RGB", (20, 40), color).save(file)
        digest = hashlib.sha256(file.read_bytes()).hexdigest()
        file.rename(media / digest)
        return {"sha256": digest, "verified": True, "label": f"1/1 {second} с из 8 с"}

    primary = "https://www.instagram.com/reel/Measure/"
    other = "https://www.instagram.com/reel/Pack/"
    data = {
        "chosen": [{"source": primary, "opened": [7, 11]},
                   {"source": "https://www.instagram.com/p/Extra/", "opened": [12]}],
        "anchor": {"url": other, "opened": [9]},
        "stages": [{"request": 14}],
        "author_claim": "Секретное объяснение",
        "views": [
            {"source": primary, "end": 7, "unchanged_in": [14], "frames": [frame(0, "red"), frame(7, "blue")]},
            {"source": other, "end": 9, "unchanged_in": [14], "frames": [frame(0, "green"), frame(4, "white")]},
            {"source": primary, "end": 11, "unchanged_in": [14], "frames": [frame(3, "yellow")]},
        ],
    }
    monkeypatch.setattr(reel_contrast, "evidence", lambda trace, idea, anchor: data)
    return data, (trace, idea, other, tmp_path / "check.jpg")


def test_reviewer_sees_visual_only_and_key_matches_sheet(comparison, monkeypatch):
    data, args = comparison
    drawn = []
    original = ImageDraw.ImageDraw.text

    def record(self, xy, text, *args, **kwargs):
        drawn.append(text)
        return original(self, xy, text, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", record)
    key = reel_contrast.contrast(*args)
    assert key["sheet_sha256"] == hashlib.sha256(args[-1].read_bytes()).hexdigest()
    assert not any("Секрет" in line or "instagram" in line for line in drawn)
    assert {"3 с. Линейка у края сумки.", "На экране: Высота", "от дна"} <= set(drawn)
    assert any("ни один" in line and "мало данных" in line for line in drawn)
    assert key["primary"] == data["chosen"][0]["source"]
    assert {v["source"] for v in key["clips"].values()} == {args[2], key["primary"]}
    main = next(v for v in key["clips"].values() if v["source"] == key["primary"])
    assert [f["label"] for f in main["frames"]] == [f"1/1 {s} с из 8 с" for s in (0, 3, 7)]
    with pytest.raises(FileExistsError):
        reel_contrast.contrast(*args)


def test_snapshot_replaced_during_check(comparison, monkeypatch):
    data, args = comparison

    def replace(trace, idea, anchor):
        idea.write_text("{}")
        return data

    monkeypatch.setattr(reel_contrast, "evidence", replace)
    with pytest.raises(ValueError, match="Idea changed"):
        reel_contrast.contrast(*args)
    assert not args[-1].exists()


@pytest.mark.parametrize("case", ["alias", "support", "preview", "missing", "same", "late", "changed"])
def test_invalid_contrast_never_creates_a_sheet(comparison, case):
    data, args = comparison
    primary, peer, followup = data["views"]
    if case == "alias":
        data["anchor"]["url"] = "https://instagram.com/owner/p/Measure"
    elif case == "support":
        data["anchor"]["url"] = "https://www.instagram.com/reel/Extra/"
    elif case == "preview":
        peer["frames"][0]["label"] = "Превью результата №1"
    elif case == "missing":
        data["anchor"]["opened"] = []
    elif case == "same":
        peer["frames"] = primary["frames"] + followup["frames"]
    elif case == "late":
        peer["unchanged_in"] = [20]
    else:
        (args[0].parent / "run.jsonl.media" / peer["frames"][0]["sha256"]).write_bytes(b"changed")
    with pytest.raises(ValueError):
        reel_contrast.contrast(*args)
    assert not args[-1].exists()
