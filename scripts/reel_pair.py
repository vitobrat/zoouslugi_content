"""Draw a private, offline review sheet for scripts.reel_evidence --pair."""

import hashlib
from io import BytesIO
from pathlib import Path
import re

from PIL import Image, ImageDraw, ImageFont, ImageOps


def _frames(data: dict) -> list:
    """Keep distinct moments of the selected original, never a search preview."""
    primary = data["chosen"][0]
    frames = {}
    for row in data["views"]:
        if row["end"] not in primary["opened"] or row["source"] != primary["source"]:
            continue
        if data["stages"][0]["request"] not in row["unchanged_in"]:
            raise ValueError("Primary not delivered at selection")
        for frame in row["frames"]:
            label, digest = frame["label"], frame["sha256"]
            if not frame["verified"] or not re.fullmatch("[0-9a-f]{64}", digest):
                raise ValueError("Unverified original")
            position = re.fullmatch(r"(\d+)/\d+(?: (\d+(?:\.\d+)?) с из \d+(?:\.\d+)? с)?", label)
            if not position or (row["media"] == "video" and not position[2]):
                raise ValueError(f"Unknown original position: {label}")
            key = (int(position[1]), float(position[2] or 0), digest)
            frames.setdefault(key, {"view": row["end"], "label": label, "sha256": digest})
    if not frames:
        raise ValueError("No verified visual for the selected original")
    return [frames[key] for key in sorted(frames)]


def _wrap(text: str, font, width: int) -> str:
    """Preserve paragraph boundaries, including a separate last line."""
    lines = []
    for paragraph in text.split("\n"):
        line = ""
        for word in paragraph.split(" "):
            candidate = f"{line} {word}" if line else word
            if font.getlength(candidate) > width:
                if font.getlength(word) > width:
                    raise ValueError("Unbreakable text is too wide for review")
                lines.append(line)
                line = word
            else:
                line = candidate
        lines.append(line)
    return "\n".join(lines)


def render(trace: Path, data: dict, destination: Path) -> dict:
    """Write independent timelines without the author's explanation or audio."""
    source = data["chosen"][0]["source"]
    frames = _frames(data)
    author = next(row["author"] for row in data["views"] if row["end"] == frames[0]["view"])
    credit = f"@{author}   {source}" if author else source
    regular = ImageFont.truetype("DejaVuSans.ttf", 33)
    bold = ImageFont.truetype("DejaVuSans-Bold.ttf", 39)
    small = ImageFont.truetype("DejaVuSans.ttf", 25)
    ink, blue = "#15253a", "#23539b"
    blocks, start = [], 0
    for action, step in zip(data["actions"], data["script_only"], strict=True):
        if "На экране:" in action:
            raise ValueError("Ambiguous screen marker in visual")
        end = start + step["seconds"]
        rows = [(f"{start:g}–{end:g} с", small, blue), (action, regular, ink)]
        if step["marked_text"]:
            rows.append((step["marked_text"], bold, ink))
        y, content = 28, []
        for text, font, color in rows:
            wrapped = _wrap(text, font, 712)
            content.append((y, wrapped, font, color))
            y += 26 + len(wrapped.split("\n")) * (font.size + 13)
        blocks.append((y, content))
        start = end

    # Column lengths depend on sample count and scene count independently.
    height = max(700 * len(frames), sum(h + 24 for h, _ in blocks))
    if height > 24000 or small.getlength(credit) > 1140:
        raise ValueError("Review sheet too large")
    sheet = Image.new("RGB", (1216, height + 152), "#eef2f6")
    draw = ImageDraw.Draw(sheet)
    draw.text((28, 18), "Оригинал", ink, bold)
    draw.text((412, 18), "ЗооУслуги · сценарий", ink, bold)
    draw.text((28, 78), credit, blue, small)
    for i, frame in enumerate(frames):
        digest = frame["sha256"]
        raw = (Path(f"{trace}.media") / digest).read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("Original changed after verification")
        top = 128 + i * height // len(frames)
        draw.text((28, top), frame["label"], blue, small)
        with Image.open(BytesIO(raw), formats=("JPEG", "PNG")) as image:
            sheet.paste(ImageOps.pad(image.convert("RGB"), (360, 640), color=ink), (28, top + 36))
    extra = (height - sum(h + 24 for h, _ in blocks)) // len(blocks)
    top = 128
    for h, content in blocks:
        draw.rectangle((412, top, 1188, top + h + extra), fill="white")
        for offset, text, font, color in content:
            draw.multiline_text((444, top + offset + extra // 2), text, color, font, spacing=10)
        top += h + extra + 24
    buffer = BytesIO()
    sheet.save(buffer, "JPEG", quality=94, subsampling=0)
    with destination.open("xb") as file:
        file.write(buffer.getbuffer())
    return {"source": source, "frames": frames, "sha256": hashlib.sha256(buffer.getbuffer()).hexdigest()}
