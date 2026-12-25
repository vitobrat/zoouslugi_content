"""Provide the local GSAP scaffold and a read-only native preflight."""

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

from pi_runtime.render_slots import render_slot
from pi_runtime.snapshots import check
from pi_runtime.video import _process
from workbench.domain.model import Draft
from workbench.infrastructure.pi_archive import inventory, pack, unpack
from workbench.infrastructure.pi_dependencies import validate_dependencies

ROOT = Path(__file__).resolve().parents[2]


def starter(target: Path, count: int) -> None:
    """Create one independent design surface per card, with a real seekable clock."""
    target.mkdir()
    shutil.copyfile(ROOT / "node_modules/gsap/dist/gsap.min.js", target / "gsap.min.js")
    cards = "\n".join(f'<section class="card" id="card-{n + 1}"></section>' for n in range(count))
    (target / "index.html").write_text(f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<style>
body {{ margin:0 }}
main {{ position:relative; width:1080px; height:1350px; overflow:hidden }}
.card {{ position:absolute; inset:0; visibility:hidden }}
</style>
<script src="gsap.min.js"></script></head><body>
<main data-composition-id="carousel" data-width="1080" data-height="1350" data-start="0" data-duration="{count}">
{cards}
</main>
<script>
window.__timelines = window.__timelines || {{}};
const tl = gsap.timeline({{paused:true}});
const cards = gsap.utils.toArray(".card");
cards.forEach((card, index) => {{
  tl.set(card, {{visibility:"visible"}}, index);
  if (index + 1 < cards.length) tl.set(card, {{visibility:"hidden"}}, index + 1);
}});
tl.to({{}}, {{duration:cards.length}}, 0);
window.__timelines["carousel"] = tl;
</script>
</body></html>
""", encoding="utf-8")


def preflight(source: Path, mode: str, times: list) -> list[str]:
    """Check only verified archive contents, using the final export sandbox."""
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        archive = root / "source.zip"
        pack(source, inventory(source), {}, archive)
        unpack(archive, root / "export")
        frozen = root / "export/source"
        validate_dependencies(frozen)
        with render_slot():
            if mode == "video":
                _process(frozen, None)
                return []
            report = check(frozen, times)
            return sorted({f["code"] for f in report["lint"]["findings"] if f["severity"] == "warning"})


if __name__ == "__main__":
    try:
        work = Path(os.environ["PI_STUDIO_WORK_DIR"])
        times = json.loads(sys.argv[1])
        if (not isinstance(times, list) or len(times) > Draft.step_limit("carousel")
                or any(type(t) not in (int, float) or not 0 <= t <= 300 for t in times)
                or any(a >= b for a, b in zip(times, times[1:]))):
            raise ValueError("Укажите возрастающие времена проверки карточек.")
        mode = os.environ.get("PI_STUDIO_MODE", "carousel" if times else "video")
        if (mode == "carousel") != bool(times):
            raise ValueError("Укажите times для карусели, пустой массив для видео.")
        warnings = preflight(work / "source", mode, times)
        print("Проверка пройдена.", "Предупреждения: " + ", ".join(warnings) if warnings else "")
    except (ValueError, OSError) as exc:
        print(str(exc)[:1500])
        sys.exit(1)
