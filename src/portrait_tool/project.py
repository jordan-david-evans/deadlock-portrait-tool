"""A 'project' is the list of picture choices; building turns it into one VPK."""
from __future__ import annotations

import hashlib
import json
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from . import __version__, imaging, vpk, vtex
from .catalog import Catalog
from .game import MARKER


@dataclass
class Replacement:
    image: str
    placement: imaging.Placement = field(default_factory=imaging.Placement)


@dataclass
class Project:
    # hero key -> slot id -> Replacement
    heroes: dict[str, dict[str, Replacement]] = field(default_factory=dict)

    def set(self, hero: str, slot: str, rep: Replacement) -> None:
        self.heroes.setdefault(hero, {})[slot] = rep

    def clear(self, hero: str, slot: str | None = None) -> None:
        if slot is None:
            self.heroes.pop(hero, None)
        elif hero in self.heroes:
            self.heroes[hero].pop(slot, None)
            if not self.heroes[hero]:
                del self.heroes[hero]

    def get(self, hero: str, slot: str) -> Replacement | None:
        return self.heroes.get(hero, {}).get(slot)

    def count(self) -> int:
        return sum(len(v) for v in self.heroes.values())

    # ---- save / load ----
    def to_json(self) -> str:
        return json.dumps(
            {
                "tool": "deadlock-portrait-tool",
                "version": 1,
                "heroes": {
                    h: {s: {"image": r.image, "placement": r.placement.to_dict()} for s, r in slots.items()}
                    for h, slots in self.heroes.items()
                },
            },
            indent=2,
        )

    @classmethod
    def from_json(cls, text: str, base: Path | None = None) -> "Project":
        d = json.loads(text)
        p = cls()
        for h, slots in d.get("heroes", {}).items():
            for s, r in slots.items():
                img = Path(r["image"])
                if base and not img.is_absolute():
                    img = base / img
                p.set(h, s, Replacement(str(img), imaging.Placement.from_dict(r.get("placement"))))
        return p

    def save(self, path: Path) -> None:
        path.write_text(self.to_json(), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "Project":
        if zipfile.is_zipfile(path):
            return cls.load_bundle(path, path.parent / (path.stem + "_images"))
        return cls.from_json(path.read_text(encoding="utf-8"), base=path.parent)

    # ---- .dlportraits bundle: project.json + the pictures, in one zip ----
    def save_bundle(self, path: Path) -> None:
        names: dict[str, str] = {}
        copy = Project()
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for h, slots in self.heroes.items():
                for s, r in slots.items():
                    if r.image not in names:
                        data = Path(r.image).read_bytes()
                        name = f"images/{hashlib.sha1(data).hexdigest()[:16]}{Path(r.image).suffix.lower()}"
                        z.writestr(name, data)
                        names[r.image] = name
                    copy.set(h, s, Replacement(names[r.image], r.placement))
            z.writestr("project.json", copy.to_json())

    @classmethod
    def load_bundle(cls, path: Path, image_dir: Path) -> "Project":
        image_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path) as z:
            proj = cls.from_json(z.read("project.json").decode("utf-8"))
            for slots in proj.heroes.values():
                for r in slots.values():
                    member = r.image.replace("\\", "/")
                    if not member.startswith("images/") or ".." in member:
                        raise ValueError(f"unexpected file in project: {member}")
                    dest = image_dir / Path(member).name
                    if not dest.exists():
                        dest.write_bytes(z.read(member))
                    r.image = str(dest)
        return proj


def build_files(
    project: Project, catalog: Catalog, progress: Callable[[str], None] = lambda _m: None
) -> tuple[dict[str, bytes], list[str]]:
    """Return ({vpk path: .vtex_c bytes}, [warnings])."""
    files: dict[str, bytes] = {}
    warnings: list[str] = []
    sources: dict[str, object] = {}
    for hero_key, slots in project.heroes.items():
        hero = catalog.by_key.get(hero_key)
        if hero is None:
            warnings.append(f"{hero_key}: hero not found in this game version, skipped")
            continue
        for slot_id, rep in slots.items():
            main = hero.images.get(slot_id)
            if main is None:
                warnings.append(f"{hero.name}: '{slot_id}' does not exist for this hero, skipped")
                continue
            try:
                if rep.image not in sources:
                    sources[rep.image] = imaging.load_image(rep.image)
                src = sources[rep.image]
            except Exception as e:  # noqa: BLE001
                warnings.append(f"{hero.name} / {slot_id}: could not open {rep.image} ({e})")
                continue
            progress(f"{hero.name}: {slot_id}")
            for target in catalog.targets(main):
                stock = catalog.stock_bytes(target)
                info = vtex.parse(stock)
                fitted = imaging.fit(src, (info.width, info.height), rep.placement)
                files[target] = vtex.rebuild(stock, fitted)
    manifest = {
        "tool": "deadlock-portrait-tool",
        "tool_version": __version__,
        "built": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "replacements": {h: sorted(s) for h, s in project.heroes.items()},
    }
    files[MARKER] = json.dumps(manifest, indent=1).encode()
    return files, warnings


def build_vpk(
    project: Project, catalog: Catalog, output: Path, progress: Callable[[str], None] = lambda _m: None
) -> tuple[Path, list[str]]:
    if project.count() == 0:
        raise ValueError("Nothing to export yet: choose at least one picture.")
    files, warnings = build_files(project, catalog, progress)
    if len(files) <= 1:
        raise ValueError("None of the chosen pictures could be built:\n" + "\n".join(warnings))
    progress("Writing VPK")
    return vpk.pack_vpk(files, output), warnings
