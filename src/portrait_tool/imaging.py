"""Fit a user's picture into the exact size a portrait slot needs."""
from __future__ import annotations

from dataclasses import asdict, dataclass

from PIL import Image, ImageDraw, ImageOps

MODES = {
    "fill": "Fill (crop edges)",
    "fit": "Fit (keep whole picture)",
    "stretch": "Stretch",
}


@dataclass
class Placement:
    mode: str = "fill"
    zoom: float = 1.0  # 1.0 = exact fill/fit, >1 zooms in
    pan_x: float = 0.0  # -1 (left) .. 1 (right)
    pan_y: float = 0.0  # -1 (top) .. 1 (bottom)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> "Placement":
        d = d or {}
        return cls(
            mode=d.get("mode", "fill") if d.get("mode") in MODES else "fill",
            zoom=float(d.get("zoom", 1.0)),
            pan_x=float(d.get("pan_x", 0.0)),
            pan_y=float(d.get("pan_y", 0.0)),
        )


def load_image(path: str) -> Image.Image:
    img = Image.open(path)
    img = ImageOps.exif_transpose(img)
    if getattr(img, "is_animated", False):
        img.seek(0)
    return img.convert("RGBA")


def fit(src: Image.Image, size: tuple[int, int], p: Placement) -> Image.Image:
    """Return an RGBA image of exactly `size` placed according to `p`."""
    tw, th = size
    src = src.convert("RGBA")
    if p.mode == "stretch":
        base = src.resize((tw, th), Image.Resampling.LANCZOS)
        if abs(p.zoom - 1.0) < 1e-3 and not (p.pan_x or p.pan_y):
            return base
        src = base
        scale = 1.0
    else:
        sx, sy = tw / src.width, th / src.height
        scale = max(sx, sy) if p.mode == "fill" else min(sx, sy)
    scale *= max(0.05, p.zoom)
    nw, nh = max(1, round(src.width * scale)), max(1, round(src.height * scale))
    scaled = src.resize((nw, nh), Image.Resampling.LANCZOS)
    # Centered position, then pan by up to half of the slack (or half the target when smaller).
    slack_x = abs(nw - tw) / 2 or tw / 2
    slack_y = abs(nh - th) / 2 or th / 2
    x = round((tw - nw) / 2 - p.pan_x * slack_x)
    y = round((th - nh) / 2 - p.pan_y * slack_y)
    out = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    out.paste(scaled, (x, y))  # canvas is empty, so a straight copy keeps alpha exact
    return out


def checkerboard(size: tuple[int, int], cell: int = 8) -> Image.Image:
    img = Image.new("RGBA", size, (58, 58, 64, 255))
    d = ImageDraw.Draw(img)
    for yy in range(0, size[1], cell):
        for xx in range(0, size[0], cell):
            if (xx // cell + yy // cell) % 2:
                d.rectangle([xx, yy, xx + cell - 1, yy + cell - 1], fill=(78, 78, 86, 255))
    return img


def preview(img: Image.Image, box: tuple[int, int]) -> Image.Image:
    """Scale `img` to fit `box`, composited over a checkerboard so transparency is visible."""
    scale = min(box[0] / img.width, box[1] / img.height)
    size = (max(1, round(img.width * scale)), max(1, round(img.height * scale)))
    small = img.resize(size, Image.Resampling.LANCZOS)
    bg = checkerboard(size)
    bg.alpha_composite(small)
    return bg
