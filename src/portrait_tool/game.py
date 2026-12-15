"""Find the Deadlock install, read hero names, and install/uninstall the addon VPK."""
from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

from . import vpk

MARKER = "portrait_tool/manifest.json"  # entry stored inside every VPK this tool builds


class GamePaths:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.citadel = self.root / "game" / "citadel"
        self.pak01 = self.citadel / "pak01_dir.vpk"
        self.addons = self.citadel / "addons"
        self.gameinfo = self.citadel / "gameinfo.gi"
        self.gameinfo_backup = self.citadel / "gameinfo.gi.portrait_tool_backup"
        self.hero_names = (
            self.citadel / "resource" / "localization" / "citadel_gc_hero_names" / "citadel_gc_hero_names_english.txt"
        )

    def valid(self) -> bool:
        return self.pak01.exists() and self.gameinfo.exists()


def is_deadlock_root(p: Path) -> bool:
    return GamePaths(p).valid()


def find_deadlock_root() -> Path | None:
    candidates: list[Path] = []
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                steam = Path(winreg.QueryValueEx(key, "SteamPath")[0])
            candidates.append(steam / "steamapps" / "common" / "Deadlock")
            vdf = steam / "steamapps" / "libraryfolders.vdf"
            if vdf.exists():
                for m in re.finditer(r'"path"\s+"([^"]+)"', vdf.read_text(encoding="utf-8", errors="ignore")):
                    candidates.append(Path(m.group(1).replace("\\\\", "\\")) / "steamapps" / "common" / "Deadlock")
        except OSError:
            pass
        for drive in "CDEFG":
            candidates.append(Path(f"{drive}:/SteamLibrary/steamapps/common/Deadlock"))
            candidates.append(Path(f"{drive}:/Program Files (x86)/Steam/steamapps/common/Deadlock"))
    else:
        home = Path.home()
        candidates += [
            home / ".steam/steam/steamapps/common/Deadlock",
            home / ".local/share/Steam/steamapps/common/Deadlock",
        ]
    for c in candidates:
        if is_deadlock_root(c):
            return c
    return None


def read_hero_names(paths: GamePaths) -> dict[str, str]:
    """{'hero_inferno': 'Infernus', ...} from the English hero-name localization file."""
    if not paths.hero_names.exists():
        return {}
    text = paths.hero_names.read_text(encoding="utf-8-sig", errors="replace")
    names = {}
    for key, value in re.findall(r'^\s*"(hero_[a-z0-9_]+)(?::n)?"\s+"([^"]*)"', text, re.MULTILINE):
        names.setdefault(key, value)
    return names


# ---- gameinfo.gi: only the SearchPaths addon mount is touched (multiplayer safe) ----

_SEARCH_PATHS_RX = re.compile(r"(SearchPaths\s*\{)(.*?)(\})", re.IGNORECASE | re.DOTALL)
_ADDONS_ACTIVE_RX = re.compile(r'^\s*Game\s+"?citadel/addons"?\b', re.IGNORECASE | re.MULTILINE)
_ADDONS_COMMENTED_RX = re.compile(r'^(\s*)//\s*(Game\s+"?citadel/addons"?.*)$', re.IGNORECASE | re.MULTILINE)
_GAME_CITADEL_RX = re.compile(r'^([ \t]*)(Game[ \t]+"?citadel"?[ \t]*)$', re.MULTILINE)


def addons_enabled(paths: GamePaths) -> bool:
    m = _SEARCH_PATHS_RX.search(paths.gameinfo.read_text(encoding="utf-8", errors="replace"))
    return bool(m and _ADDONS_ACTIVE_RX.search(m.group(2)))


def enable_addons(paths: GamePaths) -> bool:
    """Make sure `Game citadel/addons` is mounted. Returns True if gameinfo.gi was changed."""
    text = paths.gameinfo.read_text(encoding="utf-8", errors="replace")
    m = _SEARCH_PATHS_RX.search(text)
    if not m:
        raise RuntimeError("Could not find SearchPaths in gameinfo.gi")
    head, body, tail = m.groups()
    if _ADDONS_ACTIVE_RX.search(body):
        return False
    if _ADDONS_COMMENTED_RX.search(body):
        body = _ADDONS_COMMENTED_RX.sub(r"\1\2", body, count=1)
    else:
        gm = _GAME_CITADEL_RX.search(body)
        if not gm:
            raise RuntimeError("Could not find 'Game citadel' in gameinfo.gi SearchPaths")
        indent = gm.group(1)
        lines = []
        if not re.search(r'^\s*Mod\s+"?citadel"?\b(?!/)', body, re.IGNORECASE | re.MULTILINE):
            lines.append(f"{indent}Mod\t\t\t\tcitadel")
        if not re.search(r'^\s*Write\s+"?citadel"?\b(?!/)', body, re.IGNORECASE | re.MULTILINE):
            lines.append(f"{indent}Write\t\t\tcitadel")
        lines.append(f"{indent}Game\t\t\tcitadel/addons")
        body = body[: gm.start()] + "\n".join(lines) + "\n" + body[gm.start() :]
    if not paths.gameinfo_backup.exists():
        shutil.copy2(paths.gameinfo, paths.gameinfo_backup)
    paths.gameinfo.write_text(text[: m.start()] + head + body + tail + text[m.end() :], encoding="utf-8")
    return True


# ---- addon slots ----

_PAK_RX = re.compile(r"^pak(\d{2})_dir\.vpk$", re.IGNORECASE)


def is_tool_vpk(path: Path) -> bool:
    try:
        return MARKER in vpk.VpkArchive(path)
    except (OSError, ValueError):
        return False


def installed_vpk(paths: GamePaths) -> Path | None:
    if not paths.addons.exists():
        return None
    for f in sorted(paths.addons.glob("pak*_dir.vpk")):
        if _PAK_RX.match(f.name) and is_tool_vpk(f):
            return f
    return None


def free_slot(paths: GamePaths) -> Path:
    used = set()
    if paths.addons.exists():
        used = {int(m.group(1)) for f in paths.addons.iterdir() if (m := _PAK_RX.match(f.name))}
    for n in range(1, 100):
        if n not in used:
            return paths.addons / f"pak{n:02d}_dir.vpk"
    raise RuntimeError("All 99 addon slots (pak01-pak99) are in use")


def install(paths: GamePaths, built_vpk: Path) -> Path:
    """Copy the VPK into addons/, replacing this tool's previous install if there is one."""
    paths.addons.mkdir(parents=True, exist_ok=True)
    dest = installed_vpk(paths) or free_slot(paths)
    shutil.copyfile(built_vpk, dest)
    enable_addons(paths)
    return dest


def uninstall(paths: GamePaths) -> Path | None:
    f = installed_vpk(paths)
    if f:
        f.unlink()
    return f
