"""Exercise the pinned renderer in the worker without calling a model."""

import tempfile
from pathlib import Path

from PIL import Image

from pi_runtime.snapshots import export
from pi_runtime.render_error import CompositionDiagnostic
from workbench.infrastructure.composition import preflight, starter


def verify(root: Path, count: int) -> None:
    """Render distinct slots and check their actual pixels."""
    source = root / "source"
    starter(source, count)
    index = source / "index.html"
    html = index.read_text()
    if count == 2:
        index.write_text(html.split("const tl =")[0] + """
const clock = {
  seek(){return this}, pause(){return this}, duration(){return 2}, getChildren(){return []},
  timeScale(){return 1}, time(){return 0}, totalDuration(){return 2}
};
window.__timelines["carousel"] = clock;
</script></body></html>
""")
        try:
            preflight(source, "carousel", [0.5, 1.5])
        except ValueError as exc:
            assert isinstance(exc.args[0], CompositionDiagnostic), exc
            assert "globalTime" in exc.args[0].repair_detail
        else:
            raise AssertionError("The invalid timeline passed the browser check")
    colors = [(20 * n, 50, 100) for n in range(count)]
    for n, color in enumerate(colors, 1):
        html = html.replace(f'id="card-{n}"', f'id="card-{n}" style="background:rgb{color}"')
    index.write_text(html)
    times = [n + 0.5 for n in range(count)]
    warnings = preflight(source, "carousel", times)
    print(count, "warnings", warnings, flush=True)
    assert not set(warnings).intersection({
        "duplicate_media_discovery_risk", "timeline_track_too_dense",
        "missing_timeline_registry", "gsap_timeline_registered_before_async_build",
    })
    export(source, root / "out", times)
    frames = sorted((root / "out").glob("*.png"))
    assert len(frames) == count
    for path, color in zip(frames, colors, strict=True):
        with Image.open(path) as image:
            assert image.size == (1080, 1350)
            actual = image.convert("RGB").getpixel((500, 500))
            assert actual == color, (path, actual, color)
    print(count, "frames verified", flush=True)


if __name__ == "__main__":
    for number in (2, 5, 10):
        with tempfile.TemporaryDirectory() as directory:
            verify(Path(directory), number)
