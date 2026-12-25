"""Run authoring tools offline, without exposing the worker's render toolchain."""

import json
import os
import shutil
import sys
import sysconfig
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(command: str) -> None:
    """Expose the current work, local resources and the installed HyperFrames CLI."""
    assigned = os.environ.get("PI_STUDIO_WORK_DIR")
    images = os.environ.get("PI_STUDIO_IMAGE_DIR")
    work = Path(assigned) if assigned else Path(images).parent if images else ROOT / "data/pi-manual"
    if work.resolve() != work or (assigned and not work.is_dir()) or (
        not assigned and not work.is_relative_to(ROOT / "data")
    ) or work == ROOT / "data":
        raise ValueError("Invalid Pi work directory.")
    work.mkdir(parents=True, exist_ok=True)
    binary = shutil.which("bwrap") or ROOT / ".runtime/bubblewrap/usr/bin/bwrap"
    args = [str(binary), "--die-with-parent", "--new-session", "--unshare-all", "--clearenv",
            "--dir", "/usr/bin", "--symlink", "usr/bin", "/bin",
            "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--dir", "/tmp/pi-home",
            "--setenv", "HOME", "/tmp/pi-home", "--setenv", "PATH", "/usr/local/bin:/usr/bin:/bin",
            "--setenv", "LANG", "C.UTF-8", "--setenv", "CI", "1", "--setenv", "PI_WORK_DIR", str(work),
            "--setenv", "npm_config_offline", "true", "--setenv", "HYPERFRAMES_NO_AUTO_INSTALL", "1",
            "--setenv", "HYPERFRAMES_SKIP_SKILLS", "1", "--setenv", "HYPERFRAMES_NO_TELEMETRY", "1",
            "--setenv", "HYPERFRAMES_NO_UPDATE_CHECK", "1"]

    def mount(path: Path | str, target: Path | str | None = None) -> None:
        args.extend(["--ro-bind", str(path), str(target or path)])

    for lib in ("/lib", "/lib64", "/usr/lib", "/etc/ld.so.cache", "/etc/localtime"):
        if Path(lib).exists():
            mount(lib)
    for name in ("bash", "sh", "env", "cat", "ls", "mkdir", "cp", "mv", "rm", "rmdir", "touch",
                 "chmod", "find", "grep", "sed", "awk", "head", "tail", "sort", "wc", "cut",
                 "tr", "dirname", "basename", "realpath", "readlink", "mktemp", "printf", "sha256sum"):
        mount(Path("/usr/bin", name).resolve(strict=True), f"/usr/bin/{name}")

    for name in ("which", "file", "date", "du"):
        path = shutil.which(name)
        if path:
            mount(Path(path).resolve(), f"/usr/bin/{name}")
    if Path("/usr/share/misc/magic.mgc").is_file():
        mount(Path("/usr/share/misc/magic.mgc").resolve(), "/usr/share/misc/magic.mgc")
    # Only the dedicated author libraries, never the application's site packages.
    python = Path(sys._base_executable).resolve(strict=True)
    stdlib = Path(sysconfig.get_path("stdlib"))
    mount(python)
    mount(stdlib)
    packages = Path("/opt/author/lib") / stdlib.name / "site-packages"
    if packages.is_dir():
        mount(packages, stdlib / "site-packages")
        args.extend(["--setenv", "OPENBLAS_NUM_THREADS", "1"])
    else:
        args.extend(["--tmpfs", str(stdlib / "site-packages")])
    libdir = Path(sysconfig.get_config_var("LIBDIR"))
    for library in libdir.glob("libpython*.so*"):
        mount(library)
    for name in ("python", "python3"):
        args.extend(["--symlink", str(python), f"/usr/local/bin/{name}"])
    mount(Path(shutil.which("node")).resolve(), "/usr/local/bin/node")
    mount(Path(shutil.which("npm")).resolve().parents[1], "/opt/npm")
    for name in ("npm", "npx"):
        args.extend(["--symlink", f"/opt/npm/bin/{name}-cli.js", f"/usr/local/bin/{name}"])

    for location in json.loads((ROOT / ".runtime/hyperframes-packages.json").read_text()):
        mount(ROOT / location, Path("/opt/hf") / location)
    args.extend(["--setenv", "NODE_PATH", "/opt/hf/node_modules"])
    args.extend(["--symlink", "/opt/hf/node_modules/hyperframes/bin/hyperframes.mjs", "/usr/local/bin/hyperframes"])
    for path in (ROOT / "brand_assets", ROOT / "content_skills", ROOT.parent / "zoouslugi_ai_rules",
                 Path.home() / ".agents/skills"):
        if path.is_dir():
            mount(path)
    skills = Path.home() / ".agents/skills"
    if skills.is_dir():
        mount(skills, "/tmp/pi-home/.agents/skills")
    args.extend(["--bind", str(work), str(work), "--chdir", str(ROOT), "--",
                 "/bin/bash", "--noprofile", "--norc", "-c", command])
    os.execv(binary, args)


if __name__ == "__main__":
    main(sys.argv[1])
