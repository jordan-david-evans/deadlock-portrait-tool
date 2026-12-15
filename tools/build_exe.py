"""Build the one-file Windows app: dist/DeadlockPortraitTool.exe

    uv sync --extra dev
    uv run python tools/build_exe.py
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    launcher = ROOT / "build" / "launcher.py"
    launcher.parent.mkdir(exist_ok=True)
    launcher.write_text("from portrait_tool.gui import main\nraise SystemExit(main())\n", encoding="utf-8")
    sep = ";" if os.name == "nt" else ":"
    cmd = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed",
        "--name", "DeadlockPortraitTool",
        "--paths", str(ROOT / "src"),
        "--add-data", f"{ROOT / 'src' / 'portrait_tool' / 'data'}{sep}portrait_tool/data",
        "--distpath", str(ROOT / "dist"),
        "--workpath", str(ROOT / "build" / "pyinstaller"),
        "--specpath", str(ROOT / "build"),
        str(launcher),
    ]
    return subprocess.call(cmd)


if __name__ == "__main__":
    raise SystemExit(main())
