"""Make an offline recognition check for a reviewer unfamiliar with the selection.

Run `python -m scripts.reel_contrast TRACE IDEA OTHER_URL SHEET.jpg > KEY.json`.
Choose a plausible alternative from the same trace before reading the rationale.
Give the reviewer just the sheet. Record their answer before opening the key.
The key identifies the author's choice, not a correct answer or an approval.
Source frames may contain branding. Keep both files private.
"""

import argparse
import hashlib
import json
import re
import secrets
import textwrap
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from scripts.reel_evidence import _post, evidence


def _clip(data: dict, opened: list[int]) -> dict:
    """Collect distinct verified moments, including follow-up views."""
    moments = {}
    views = [v for v in data["views"] if v["end"] in opened]
    for view in views:
        if view.get("media", "video") != "video" or data["stages"][0]["request"] not in view["unchanged_in"]:
            raise ValueError("Expected a Reel delivered at selection")
        for frame in view["frames"]:
            match = re.fullmatch(r"1/1 (\d+(?:\.\d+)?) с из \d+(?:\.\d+)? с", frame["label"])
            if not match or not frame["verified"]:
                raise ValueError("Expected a verified video timestamp")
            moments[float(match[1]), frame["sha256"]] = frame
    if len({time for time, _ in moments}) < 2:
        raise ValueError("Need at least two moments from each opened Reel")
    return {"source": views[0]["source"], "opened": opened,
            "frames": [moments[key] for key in sorted(moments)]}


def _alternatives(data: dict) -> dict:
    """Keep the original and a distinct, uncredited comparison in random order."""
    anchor = data["anchor"]
    for source in data["chosen"]:
        if source["source"].startswith(("https://instagram.com/", "https://www.instagram.com/")):
            if _post(source["source"]) == _post(anchor["url"]):
                raise ValueError("Comparison credited as an influence")
    main = _clip(data, data["chosen"][0]["opened"])
    other = _clip(data, anchor["opened"])
    if {f["sha256"] for f in main["frames"]} == {f["sha256"] for f in other["frames"]}:
        raise ValueError("Duplicate frame sets")
    clips = [main, other]
    secrets.SystemRandom().shuffle(clips)
    return dict(zip("АБ", clips, strict=True))


def _sheet(media: Path, clips: dict, steps: list[str]) -> Image.Image:
    """Render the visual directions and literal titles, excluding audio and analysis."""
    font = ImageFont.truetype("DejaVuSans.ttf", 23)
    heading = ImageFont.truetype("DejaVuSans-Bold.ttf", 26)
    lines = []
    for number, step in enumerate(steps, 1):
        if step.count("\nЗвук: ") != 1:
            raise ValueError("Ambiguous visual and sound boundary")
        visual, _, _ = step.partition("\nЗвук: ")
        lines.append(f"Шаг {number}")
        for paragraph in visual.split("\n"):
            lines.extend(textwrap.wrap(paragraph, width=43) or [""])
        lines.append("")
    rows = sum((len(clip["frames"]) + 4) // 5 for clip in clips.values())
    height = 220 + max(80 + rows * 444, len(lines) * 32)
    if height > 18000 or any(font.getlength(line) > 720 for line in lines):
        raise ValueError("Too large for a single sheet")
    ink, blue = "#15253a", "#23539b"
    sheet = Image.new("RGB", (2050, height), "white")
    draw = ImageDraw.Draw(sheet)
    draw.text((24, 16), "В каком ролике вы узнаёте ту же идею?  А / Б / оба / ни один / мало данных", ink, heading)
    draw.text((24, 60), "Что герой делает и почему? Или что зритель может проверить сам и по какому признаку?", ink, font)
    draw.text((24, 96), "Укажите момент и шаг сценария. Что отличает их от другого примера?", ink, font)
    draw.text((1280, 152), "Сценарий без звука", blue, heading)
    for index, line in enumerate(lines):
        draw.text((1280, 202 + 32 * index), line, blue if line.startswith("На экране:") else ink, font)
    top = 152
    for letter, clip in clips.items():
        draw.text((24, top), letter, blue, heading)
        top += 40
        for i, frame in enumerate(clip["frames"]):
            x, y = 24 + i % 5 * 248, top + i // 5 * 444
            digest = frame["sha256"]
            raw = (media / digest).read_bytes()
            if hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError("Frame changed after verification")
            with Image.open(BytesIO(raw), formats=("JPEG", "PNG")) as image:
                sheet.paste(ImageOps.pad(image.convert("RGB"), (236, 400), color=ink), (x, y))
            draw.text((x, y + 402), frame["label"].removeprefix("1/1 "), ink, font)
        top += ((len(clip["frames"]) + 4) // 5) * 444
    return sheet


def contrast(trace: Path, idea: Path, other: str, destination: Path) -> dict:
    """Write a new reviewer sheet and return the organizer's private key."""
    snapshot = idea.read_bytes()
    data = evidence(trace, idea, anchor=other)
    if idea.read_bytes() != snapshot:
        raise ValueError("Idea changed during verification")
    clips = _alternatives(data)
    steps = json.loads(snapshot)["steps"]
    sheet = _sheet(Path(f"{trace}.media"), clips, steps)
    buffer = BytesIO()
    sheet.save(buffer, "JPEG", quality=94, subsampling=0)
    with destination.open("xb") as file:
        file.write(buffer.getbuffer())
    return {"sheet_sha256": hashlib.sha256(buffer.getbuffer()).hexdigest(),
            "primary": data["chosen"][0]["source"], "clips": clips}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("idea", type=Path)
    parser.add_argument("other", help="URL of an opened, uncredited Reel; no network access.")
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    key = contrast(args.trace, args.idea, args.other, args.destination)
    print(json.dumps(key, ensure_ascii=False, indent=2))
