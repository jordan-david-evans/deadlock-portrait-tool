"""Build the Windows app as a folder: dist/DeadlockPortraitTool/DeadlockPortraitTool.exe

    uv sync --extra dev
    uv run python tools/build_exe.py

A folder build (exe + _internal/) with Windows version info and no UPX packing is
flagged by antivirus scanners far less often than a one-file build.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from portrait_tool import __version__  # noqa: E402

NAME = "DeadlockPortraitTool"
EXCLUDES = [
    "_ssl", "ssl", "_hashlib", "_lzma", "lzma", "_bz2", "bz2", "_decimal",
    "_socket", "socket", "select", "selectors", "pyexpat", "_elementtree", "xml",
    "unittest", "pydoc", "email", "http", "urllib",
]


def version_file(path: Path) -> Path:
    nums = [int(x) for x in __version__.split(".")] + [0] * 4
    v = tuple(nums[:4])
    path.write_text(
        f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={v}, prodvers={v}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1,
                    subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'jordan-david-evans'),
      StringStruct('FileDescription', 'Deadlock Portrait Tool'),
      StringStruct('FileVersion', '{__version__}'),
      StringStruct('InternalName', '{NAME}'),
      StringStruct('LegalCopyright', 'MIT License'),
      StringStruct('OriginalFilename', '{NAME}.exe'),
      StringStruct('ProductName', 'Deadlock Portrait Tool'),
      StringStruct('ProductVersion', '{__version__}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
""",
        encoding="utf-8",
    )
    return path


def main() -> int:
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    launcher = build / "launcher.py"
    launcher.write_text("from portrait_tool.gui import main\nraise SystemExit(main())\n", encoding="utf-8")
    sep = ";" if os.name == "nt" else ":"
    cmd = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--windowed", "--noupx",
        "--name", NAME,
        # Not used by the app. Leaving them out keeps the build small and avoids shipping OpenSSL,
        # xz, bzip2, mpdecimal and expat. hashlib falls back to Python's built-in md5/sha1/sha256,
        # and decimal (needed by Pillow) falls back to the pure-Python _pydecimal.
        *[a for m in EXCLUDES for a in ("--exclude-module", m)],
        "--version-file", str(version_file(build / "version_info.txt")),
        "--paths", str(ROOT / "src"),
        "--add-data", f"{ROOT / 'src' / 'portrait_tool' / 'data'}{sep}portrait_tool/data",
        "--distpath", str(ROOT / "dist"),
        "--workpath", str(build / "pyinstaller"),
        "--specpath", str(build),
        str(launcher),
    ]
    return subprocess.call(cmd)


if __name__ == "__main__":
    raise SystemExit(main())
