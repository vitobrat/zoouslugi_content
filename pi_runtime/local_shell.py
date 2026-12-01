"""Run content authoring commands with local assets but no network or agent CLIs."""

import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(command: str) -> None:
    """Mount only the caller's assigned attempt and public authoring resources."""
    output = os.environ.get("PI_STUDIO_IMAGE_DIR")
    assigned = os.environ.get("PI_STUDIO_WORK_DIR")
    work = Path(assigned) if assigned else Path(output).parent if output else ROOT / "data/pi-manual"
    if (work.resolve() != work or (assigned and not work.is_dir())
            or (not assigned and (not work.is_relative_to(ROOT / "data") or work == ROOT / "data"))):
        raise ValueError("Invalid Pi work directory.")
    work.mkdir(parents=True, exist_ok=True)
    binary = shutil.which("bwrap") or ROOT / ".runtime/bubblewrap/usr/bin/bwrap"
    args = [str(binary), "--die-with-parent", "--new-session", "--unshare-all", "--clearenv",
            "--ro-bind", "/usr", "/usr", "--tmpfs", "/usr/local", "--dir", "/usr/local/bin",
            "--symlink", "usr/bin", "/bin", "--ro-bind", "/lib", "/lib",
            "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--dir", "/tmp/opencode",
            "--dir", "/tmp/pi-home", "--setenv", "HOME", "/tmp/pi-home",
            "--setenv", "PATH", f"{ROOT}/.venv/bin:/usr/local/bin:/usr/bin:/bin",
            "--setenv", "LANG", "C.UTF-8", "--setenv", "PYTHONPATH", str(ROOT),
            "--setenv", "PI_WORK_DIR", str(work), "--setenv", "CI", "1",
            "--setenv", "HYPERFRAMES_NO_TELEMETRY", "1", "--setenv", "HYPERFRAMES_NO_UPDATE_CHECK", "1"]
    def mount(path, target=None):
        if Path(path).exists():
            args.extend(["--ro-bind", str(path), str(target or path)])

    for path in ("/lib64", "/etc/fonts", "/etc/alternatives", "/etc/ld.so.cache", "/etc/localtime"):
        mount(path)
    for path in ("pi_runtime", "renderer", "node_modules", ".venv", "brand_assets", "content_skills",
                 "package.json",
                 ".runtime/browser", ".runtime/browser.json", ".runtime/bubblewrap",
                 ".runtime/audio/models", ".runtime/audio/piper-venv"):
        mount(ROOT / path)
    for path in (ROOT.parent / "zoouslugi_ai_rules", Path.home() / ".agents/skills", sys.base_prefix):
        mount(path)
    venv_python = (ROOT / ".venv/bin/python").readlink()
    if venv_python.is_absolute() and venv_python.parent.parent != Path(sys.base_prefix):
        mount(sys.base_prefix, venv_python.parent.parent)
    mount(Path(shutil.which("node")).resolve(), "/usr/local/bin/node")
    for tool in ("ffmpeg", "ffprobe"):
        mount(ROOT / f"node_modules/@{tool}-installer/linux-x64/{tool}", f"/usr/local/bin/{tool}")
    npm = shutil.which("npm")
    if npm:
        mount(Path(npm).resolve().parents[1], "/opt/npm")
        for name in ("npm", "npx"):
            args.extend(["--symlink", f"/opt/npm/bin/{name}-cli.js", f"/usr/local/bin/{name}"])
    args.extend(["--bind", str(work), str(work), "--chdir", str(ROOT), "--",
                 "/bin/bash", "--noprofile", "--norc", "-c", command])
    # This script runs via python -I; do not import from the user's work tree.
    sys.path.insert(0, str(ROOT))
    from pi_runtime.render_slots import render_slot

    with render_slot() as fd:
        os.set_inheritable(fd, True)
        os.execv(binary, [args[0], "--sync-fd", str(fd), *args[1:]])


if __name__ == "__main__":
    main(sys.argv[1])
