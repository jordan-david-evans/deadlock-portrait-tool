"""Command-line interface. Running with no arguments opens the app window."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__, game
from .catalog import Catalog
from .project import Project, build_vpk
from .slots import SLOTS


def _paths(arg: str | None) -> game.GamePaths:
    root = Path(arg) if arg else game.find_deadlock_root()
    if root is None or not game.is_deadlock_root(root):
        sys.exit("Deadlock was not found. Pass --game <folder that contains 'game/citadel'>.")
    return game.GamePaths(root)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        from .gui import main as gui_main

        return gui_main()

    ap = argparse.ArgumentParser(prog="deadlock-portrait-tool", description="Replace Deadlock hero portraits.")
    ap.add_argument("--version", action="version", version=__version__)
    ap.add_argument("--game", help="Deadlock install folder (auto-detected if omitted)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("gui", help="open the app window")
    sub.add_parser("heroes", help="list heroes and the portrait states each one has")

    b = sub.add_parser("build", help="build a VPK from a saved project (.json)")
    b.add_argument("project")
    b.add_argument("-o", "--output", default="pak01_dir.vpk")
    b.add_argument("--install", action="store_true", help="also copy it into Deadlock's addons folder")

    sub.add_parser("uninstall", help="remove this tool's VPK from the addons folder")
    a = ap.parse_args(argv)

    if a.cmd == "gui":
        from .gui import main as gui_main

        return gui_main()

    paths = _paths(a.game)
    if a.cmd == "heroes":
        cat = Catalog(paths)
        for h in cat.heroes:
            states = ", ".join(s.id for s in SLOTS if s.id in h.images)
            print(f"{h.key:24} {h.name:18} {'' if h.released else '(unreleased) '}{states}")
        return 0
    if a.cmd == "build":
        cat = Catalog(paths)
        out, warnings = build_vpk(Project.load(Path(a.project)), cat, Path(a.output), lambda m: print(" ", m))
        for w in warnings:
            print("warning:", w)
        print(f"Built {out} ({out.stat().st_size / 1e6:.1f} MB)")
        if a.install:
            print("Installed to", game.install(paths, out))
        return 0
    if a.cmd == "uninstall":
        removed = game.uninstall(paths)
        print(f"Removed {removed}" if removed else "Nothing to remove.")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
