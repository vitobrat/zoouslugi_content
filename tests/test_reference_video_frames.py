"""Check late reveals and targeted reads without a public network request."""

import io
import subprocess

import pytest
from PIL import Image

refs = pytest.importorskip("pi_runtime.instagram_reference")


def test_late_reveal_uses_the_same_download(monkeypatch, tmp_path):
    """Only the final second contains the white end card."""
    clip = tmp_path / "reveal.mp4"
    ffmpeg = refs.ROOT / "node_modules/@ffmpeg-installer/linux-x64/ffmpeg"
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=black:s=96x160:r=10:d=10",
                    "-vf", r"drawbox=color=white:t=fill:enable=gte(t\,9)", str(clip)], check=True, timeout=8)
    downloads = iter([clip.read_bytes()])
    monkeypatch.setattr(refs, "fetch_media", lambda url, limit: next(downloads))
    frames = refs.video_frames("offline", tmp_path)
    assert [label.split()[0] for label, _ in frames] == ["0.0", "1.2", "5.0", "8.5", "9.5"]
    levels = [Image.open(io.BytesIO(data)).convert("L").getpixel((80, 80)) for _, data in frames]
    assert max(levels[:-1]) < 10 and levels[-1] > 240


@pytest.mark.parametrize("failure", [b"", b"same", OSError(), subprocess.TimeoutExpired("ffmpeg", 2)])
def test_optional_ending_cannot_replace_or_break_overview(monkeypatch, tmp_path, failure):
    monkeypatch.setattr(refs, "fetch_media", lambda url, limit: b"mock")

    def read(args, timeout):
        if "-ss" not in args:
            return b"10"
        if float(args[args.index("-ss") + 1]) > 9:
            if isinstance(failure, Exception):
                raise failure
            return failure
        return b"same"

    monkeypatch.setattr(refs.subprocess, "check_output", read)
    assert len(refs.video_frames("offline", tmp_path)) == 4
    detail = refs.video_frames("offline", tmp_path, at=1)
    assert [label.split()[0] for label, _ in detail] == ["1.0", "1.5", "2.0", "3.0"]
    with pytest.raises(ValueError):
        refs.video_frames("offline", tmp_path, at=10)
