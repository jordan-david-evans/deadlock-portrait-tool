"""Build and package a release.

    uv sync --extra dev
    uv run python tools/package_release.py

Outputs in release/:
  DeadlockPortraitTool-v<ver>-windows.zip   app folder + README.txt + LICENSE.txt + THIRD_PARTY_NOTICES.txt
  deadlock-portrait-tool-v<ver>-source.zip  `git archive` of HEAD (the code the app was built from)
  SHA256SUMS.txt
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import subprocess
import sys
import tkinter
import zipfile
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from portrait_tool import __version__  # noqa: E402

NAME = "DeadlockPortraitTool"
REPO = "https://github.com/jordan-david-evans/deadlock-portrait-tool"


def dist_license(dist_name: str) -> Path:
    dist = metadata.distribution(dist_name)
    for f in dist.files or []:
        if any(k in f.name.upper() for k in ("LICENSE", "COPYING")):
            return Path(dist.locate_file(f))
    raise FileNotFoundError(f"no licence file found for {dist_name}")


def third_party_notices() -> str:
    base = Path(sys.base_prefix)
    tcl_lib = Path(tkinter.Tcl().eval("info library"))
    tcl_ver = tkinter.Tcl().eval("info patchlevel")
    here = ROOT / "tools" / "licenses"
    parts = [
        (f"Python {sys.version.split()[0]} runtime (python313.dll, standard library). This file also covers "
         "the Microsoft Visual C++ runtime (VCRUNTIME140.dll) and Tcl (tcl86t.dll)", base / "LICENSE.txt"),
        (f"Tk {tcl_ver} (tk86t.dll)", tcl_lib.parent / "tk8.6" / "license.terms"),
        ("zlib 1.3.1 (zlib1.dll)", here / "zlib.txt"),
        ("libffi 3.4 (libffi-8.dll)", here / "libffi.txt"),
        (f"Pillow {metadata.version('pillow')}, including the image libraries it bundles", dist_license("pillow")),
        (f"PyInstaller {metadata.version('pyinstaller')} bootloader (GPL with bootloader exception)",
         dist_license("pyinstaller")),
    ]
    out = [
        "Third-party software included in Deadlock Portrait Tool",
        "=" * 56,
        "",
        "The Windows app bundles the components below. Their licence texts follow.",
        "",
    ]
    for title, path in parts:
        if not path.exists():
            raise FileNotFoundError(f"licence text missing for {title}: {path}")
        out += ["-" * 78, title, "-" * 78, "", path.read_text(encoding="utf-8", errors="replace").strip(), ""]
    return "\n".join(out) + "\n"


def user_readme() -> str:
    return f"""Deadlock Portrait Tool v{__version__}
{REPO}

Replace Deadlock hero portraits with your own pictures and install them as a mod.

HOW TO USE
1. Unzip this whole folder anywhere (keep DeadlockPortraitTool.exe next to its _internal folder).
2. Run DeadlockPortraitTool.exe.
3. Pick a hero, click a portrait, choose a picture, adjust it.
4. Click "Install into Deadlock", then restart the game if it was open.

To remove the mod: click "Uninstall" in the app, or delete the pakXX_dir.vpk it
created in Deadlock/game/citadel/addons/.

WHAT IT CHANGES ON YOUR PC
- Copies one pakXX_dir.vpk into Deadlock/game/citadel/addons/.
- If addons are not enabled yet, adds the standard "Game citadel/addons" line to
  gameinfo.gi and saves a backup as gameinfo.gi.portrait_tool_backup.
- Keeps its settings and your chosen pictures in %APPDATA%\\deadlock-portrait-tool.
It does not edit game settings (ConVars), does not need your Steam login, and
does not connect to the internet.

SOURCE CODE
Open source under the MIT licence (LICENSE.txt): {REPO}
Bundled third-party software and licences: THIRD_PARTY_NOTICES.txt
"""


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    if subprocess.call([sys.executable, str(ROOT / "tools" / "build_exe.py")]) != 0:
        return 1
    app = ROOT / "dist" / NAME
    if not (app / f"{NAME}.exe").exists():
        sys.exit("build did not produce the app folder")

    # Run the packaged app's self-test so a missing module fails here, not on a user's PC.
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "PORTRAIT_TOOL_SELFTEST": tmp, "APPDATA": tmp}
        subprocess.run([str(app / f"{NAME}.exe")], env=env, timeout=180)
        report_file = Path(tmp) / "selftest.json"
        report = json.loads(report_file.read_text(encoding="utf-8")) if report_file.exists() else {"ok": False}
        print("self-test:", "; ".join(report.get("steps", [])))
        if not report.get("ok"):
            sys.exit("packaged app self-test FAILED:\n" + report.get("error", "no report written"))

    rel = ROOT / "release"
    shutil.rmtree(rel, ignore_errors=True)
    rel.mkdir()
    win_zip = rel / f"{NAME}-v{__version__}-windows.zip"
    top = f"{NAME}-v{__version__}"
    with zipfile.ZipFile(win_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(app.rglob("*")):
            if f.is_file():
                z.write(f, f"{top}/{f.relative_to(app).as_posix()}")
        z.writestr(f"{top}/README.txt", user_readme().replace("\n", "\r\n"))
        z.writestr(f"{top}/LICENSE.txt", (ROOT / "LICENSE").read_text(encoding="utf-8").replace("\n", "\r\n"))
        z.writestr(f"{top}/THIRD_PARTY_NOTICES.txt", third_party_notices().replace("\r\n", "\n").replace("\n", "\r\n"))

    src_zip = rel / f"deadlock-portrait-tool-v{__version__}-source.zip"
    subprocess.check_call(
        ["git", "archive", "--format=zip", f"--prefix=deadlock-portrait-tool-v{__version__}/", "-o", str(src_zip), "HEAD"],
        cwd=ROOT,
    )
    dirty = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    if dirty:
        print("WARNING: uncommitted changes are not in the source zip:\n" + dirty)

    sums = "".join(f"{sha256(p)}  {p.name}\n" for p in (win_zip, src_zip))
    (rel / "SHA256SUMS.txt").write_text(sums, encoding="utf-8")
    for p in (win_zip, src_zip):
        print(f"{p.name}  {p.stat().st_size / 1e6:.1f} MB")
    print(sums, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
