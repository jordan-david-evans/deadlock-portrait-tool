"""Maintainer script: regenerate src/portrait_tool/data/heroes.json from the game.

End users never need this. Run it after a Deadlock patch that adds heroes:

    python tools/gen_hero_table.py --vdata <decompiled heroes.vdata> --game <Deadlock root>

Decompile heroes.vdata with Source 2 Viewer CLI:

    Source2Viewer-CLI.exe -i <Deadlock>/game/citadel/pak01_dir.vpk \
        --vpk_filepath scripts/heroes.vdata_c -o out -d
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from portrait_tool import game, vpk  # noqa: E402
from portrait_tool.slots import VDATA_FIELDS  # noqa: E402

SKIP = {"hero_testhero", "hero_targetdummy", "hero_genericperson"}
HERO_RE = re.compile(r"^\t(hero_\w+) =\s*$")
FIELD_RE = re.compile(r'^\t\t+(\w+) = (?:panorama:)?"?(.*?)"?\s*$')


def parse_vdata(text: str) -> dict[str, dict[str, str]]:
    heroes: dict[str, dict[str, str]] = {}
    cur: dict[str, str] | None = None
    for line in text.splitlines():
        m = HERO_RE.match(line)
        if m:
            cur = heroes.setdefault(m.group(1), {})
            continue
        if cur is None:
            continue
        m = FIELD_RE.match(line)
        if m and m.group(1) not in cur:
            cur[m.group(1)] = m.group(2)
    heroes.pop("hero_base", None)
    return heroes


def image_to_vpk_path(value: str) -> str:
    # file://{images}/heroes/inferno_card.psd -> panorama/images/heroes/inferno_card_psd.vtex_c
    rel = value.replace("file://{images}/", "panorama/images/")
    stem, ext = rel.rsplit(".", 1)
    return f"{stem}_{ext}.vtex_c"


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vdata", required=True)
    ap.add_argument("--game", default=None)
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "src/portrait_tool/data/heroes.json"))
    args = ap.parse_args()

    root = Path(args.game) if args.game else game.find_deadlock_root()
    if root is None:
        sys.exit("Deadlock not found; pass --game")
    paths = game.GamePaths(root)
    names = game.read_hero_names(paths)
    entries = {e.path for e in vpk.parse_vpk_dir(paths.pak01)[2]}
    backgrounds = {
        Path(p).name[: -len("_bg_psd.vtex_c")]: p
        for p in entries
        if p.startswith("panorama/images/heroes/backgrounds/") and p.endswith("_bg_psd.vtex_c")
    }

    heroes = parse_vdata(Path(args.vdata).read_text(encoding="utf-8"))
    out = []
    for key, f in heroes.items():
        images = {}
        for slot_id, field in VDATA_FIELDS.items():
            if field in f:
                p = image_to_vpk_path(f[field])
                if p in entries:
                    images[slot_id] = p
        if "card" not in images or key in SKIP:
            continue  # not a real hero (dummies, bots)
        prefix = Path(images["card"]).name[: -len("_card_psd.vtex_c")]
        name = names.get(key, key.removeprefix("hero_").replace("_", " ").title())
        words = name.lower().split()
        for cand in (norm(name), "_".join(words), words[-1], prefix, key.removeprefix("hero_")):
            if cand in backgrounds:
                images["background"] = backgrounds[cand]
                break
        out.append(
            {
                "key": key,
                "name": name,
                "prefix": prefix,
                "released": f.get("m_eHeroDevelopmentState") == "EHeroDevState_Release"
                and f.get("m_bDisabled", "false") == "false",
                "images": images,
            }
        )
    out.sort(key=lambda h: (not h["released"], h["name"].lower()))
    # Card images in the game that belong to no hero (dummies, generic art): never list them as new heroes.
    used = {h["prefix"] for h in out}
    card_rx = re.compile(r"^panorama/images/heroes/([a-z0-9_]+)_card_psd\.vtex_c$")
    ignored = sorted({m.group(1) for p in entries if (m := card_rx.match(p))} - used)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(
        json.dumps({"heroes": out, "ignored_prefixes": ignored}, indent=1) + "\n", encoding="utf-8"
    )
    print(f"wrote {len(out)} heroes ({sum(h['released'] for h in out)} released) -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
