"""Exercise the MP4 publication check with an incomplete final packet."""

import subprocess
from pathlib import Path

import pytest

from pi_runtime.video import verify_video
from workbench_harness import video_bytes


def test_reject_incomplete_mp4(tmp_path):
    """A seekable header alone does not guarantee all frames are present."""
    ffmpeg = Path(__file__).resolve().parents[1] / "node_modules/@ffmpeg-installer/linux-x64/ffmpeg"
    clip = tmp_path / "clip.mp4"
    full = video_bytes()
    for data in (full, full[:-5]):
        clip.write_bytes(data)
        decoded = subprocess.run([ffmpeg, "-v", "error", "-xerror", "-i", clip, "-f", "null", "-"],
                                 capture_output=True, timeout=15)
        print(len(data), "bytes", decoded.returncode, decoded.stderr[:240])
        if data == full:
            assert decoded.returncode == 0
            verify_video(clip)
        else:
            assert decoded.returncode != 0
            with pytest.raises(ValueError):
                verify_video(clip)
