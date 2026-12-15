"""Hero list and portrait file lookup against the player's own Deadlock install."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from importlib import resources
from pathlib import Path

from PIL import Image

from . import game, vpk, vtex
from .slots import SLOTS

HEROES_DIR = "panorama/images/heroes/"
_SUFFIX = {
    "card": "_card_psd.vtex_c",
    "card_critical": "_card_critical_psd.vtex_c",
    "card_gloat": "_card_gloat_psd.vtex_c",
    "small": "_sm_psd.vtex_c",
    "minimap": "_mm_psd.vtex_c",
    "topbar": "_vertical_psd.vtex_c",
}


@dataclass
class Hero:
    key: str
    name: str
    prefix: str
    released: bool
    images: dict[str, str] = field(default_factory=dict)  # slot id -> main vpk path


def _bundled_table() -> dict:
    return json.loads(resources.files("portrait_tool").joinpath("data/heroes.json").read_text(encoding="utf-8"))


class Catalog:
    def __init__(self, paths: game.GamePaths):
        self.paths = paths
        self.archive = vpk.VpkArchive(paths.pak01)
        self._all = self.archive.paths()
        names = game.read_hero_names(paths)
        table = _bundled_table()

        self.heroes: list[Hero] = []
        for h in table["heroes"]:
            images = {k: v for k, v in h["images"].items() if v in self.archive}
            if images:
                name = names.get(h["key"], h["name"])
                self.heroes.append(Hero(h["key"], name, h["prefix"], h["released"], images))

        # Heroes added by a game patch after this tool's table was generated.
        known = {h.prefix for h in self.heroes} | set(table.get("ignored_prefixes", []))
        rx = re.compile(re.escape(HEROES_DIR) + r"([a-z0-9_]+)_card_psd\.vtex_c$")
        for p in self._all:
            m = rx.match(p)
            if m and m.group(1) not in known:
                prefix = m.group(1)
                images = {
                    sid: HEROES_DIR + prefix + suf for sid, suf in _SUFFIX.items() if HEROES_DIR + prefix + suf in self.archive
                }
                name = names.get(f"hero_{prefix}", prefix.replace("_", " ").title())
                self.heroes.append(Hero(f"hero_{prefix}", name, prefix, True, images))
        self.heroes.sort(key=lambda h: (not h.released, h.name.lower()))
        self.by_key = {h.key: h for h in self.heroes}

    def targets(self, main_path: str) -> list[str]:
        """The file to replace plus any re-compiled copies of it (e.g. foo_sm_psd_1a2b3c4d.vtex_c)."""
        stem = main_path[: -len("_psd.vtex_c")] if main_path.endswith("_psd.vtex_c") else main_path[: -len(".vtex_c")]
        rx = re.compile(re.escape(stem) + r"(_psd_[0-9a-f]{6,8}|_png)\.vtex_c$")
        return [main_path] + sorted(p for p in self._all if rx.match(p))

    @lru_cache(maxsize=512)
    def stock_bytes(self, path: str) -> bytes:
        return self.archive.read(path)

    def size_of(self, path: str) -> tuple[int, int]:
        info = vtex.parse(self.stock_bytes(path))
        return info.width, info.height

    @lru_cache(maxsize=256)
    def stock_image(self, path: str) -> Image.Image | None:
        try:
            return vtex.decode(self.stock_bytes(path))
        except Exception:
            return None

    def slots_for(self, hero: Hero) -> list:
        return [s for s in SLOTS if s.id in hero.images]
