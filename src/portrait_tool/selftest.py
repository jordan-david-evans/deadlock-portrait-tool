"""Checks that a packaged build still works (run with PORTRAIT_TOOL_SELFTEST=<output folder>).

Used by tools/package_release.py: it proves the excluded modules weren't needed.
"""
from __future__ import annotations

import json
import tkinter
import traceback
from pathlib import Path

from PIL import Image, ImageTk


def run(out_dir: str) -> int:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    report: dict = {"ok": False, "steps": []}
    try:
        from . import game, imaging, vpk
        from .catalog import Catalog
        from .project import Project, Replacement, build_vpk

        src = Image.new("RGBA", (300, 200), (200, 40, 40, 255))
        paths = {}
        for ext in ("png", "jpg", "webp", "bmp", "gif"):
            p = out / f"in.{ext}"
            (src.convert("RGB") if ext in ("jpg", "bmp") else src).save(p)
            paths[ext] = p
            imaging.load_image(str(p))
        report["steps"].append("image formats")

        root = tkinter.Tk()
        ImageTk.PhotoImage(src, master=root)
        root.destroy()
        report["steps"].append("tk")

        proj = Project()
        proj.set("hero_inferno", "card", Replacement(str(paths["png"])))
        proj.save_bundle(out / "t.dlportraits")
        Project.load_bundle(out / "t.dlportraits", out / "imgs")
        report["steps"].append("project bundle")

        groot = game.find_deadlock_root()
        if groot:
            cat = Catalog(game.GamePaths(groot))
            built, _ = build_vpk(proj, cat, out / "pak_dir.vpk")
            assert game.MARKER in vpk.VpkArchive(built)
            report["steps"].append(f"vpk build ({len(cat.heroes)} heroes)")
        else:
            report["steps"].append("vpk build skipped (no game)")
        report["ok"] = True
    except Exception:  # noqa: BLE001
        report["error"] = traceback.format_exc()
    (out / "selftest.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    return 0 if report["ok"] else 1
