import struct
from pathlib import Path

import pytest
from PIL import Image

from portrait_tool import game, imaging, vpk, vtex
from portrait_tool.project import Project, Replacement


def make_vtex(w=40, h=60, fmt=vtex.FMT_BGRA8888, mips=3, extras=((1, b"\xab" * 32),), pixels=None) -> bytes:
    """A minimal compiled texture laid out like the game's: header, RED2, DATA (+extras), pixels."""
    red2 = b"R" * 64
    hdr = [1, 8, 0.5, 0.5, 0.5, 1.0, w, h, 1, fmt, mips, 0, 8 if extras else 0, len(extras)]
    data = bytearray(struct.pack("<HH4fHHHBBIII", *hdr))
    payload_pos = len(data) + 12 * len(extras)
    payloads = b""
    for i, (t, blob) in enumerate(extras):
        entry = len(data) + i * 12
        data += struct.pack("<III", t, payload_pos + len(payloads) - (entry + 4), len(blob))
        payloads += blob
    data += payloads
    red2_off, data_off = 48, 48 + len(red2)
    head = bytearray(struct.pack("<IHHII", data_off + len(data), 12, 1, 8, 2))
    head += b"RED2" + struct.pack("<II", red2_off - 20, len(red2))
    head += b"DATA" + struct.pack("<II", data_off - 32, len(data))
    head += b"\x00" * (red2_off - len(head))
    if pixels is None:
        pixels = b"\x00" * sum(max(1, w >> i) * max(1, h >> i) * 4 for i in range(mips))
    return bytes(head) + red2 + bytes(data) + pixels


def test_parse_and_rebuild_keeps_container():
    stock = make_vtex()
    info = vtex.parse(stock)
    assert (info.width, info.height, info.fmt, info.mips) == (40, 60, vtex.FMT_BGRA8888, 3)
    img = Image.new("RGBA", (40, 60), (255, 0, 0, 128))
    out = vtex.rebuild(stock, img)
    assert len(out) == len(stock)
    assert out[48:112] == stock[48:112]  # RED2 untouched
    new = vtex.parse(out)
    assert (new.width, new.height, new.fmt, new.mips) == (40, 60, vtex.FMT_BGRA8888, 3)
    px = vtex.decode(out).getpixel((5, 5))
    assert px == (255, 0, 0, 128)
    # BGRA byte order on disk, mip0 last
    assert out[-4:] == bytes([0, 0, 255, 128])


def test_rebuild_converts_bc7_and_drops_compressed_mip_info():
    w, h, mips = 32, 32, 2
    bc7 = b"\x00" * ((w // 4) * (h // 4) * 16 + (w // 8) * (h // 8) * 16)
    stock = make_vtex(w, h, vtex.FMT_BC7, mips, extras=((1, b"F" * 16), (3, b"C" * 8)), pixels=bc7)
    out = vtex.rebuild(stock, Image.new("RGBA", (w, h), (0, 255, 0, 255)))
    info = vtex.parse(out)
    assert info.fmt == vtex.FMT_BGRA8888
    assert info.data_offset + info.data_size == struct.unpack_from("<I", out, 0)[0]
    assert len(out) - (info.data_offset + info.data_size) == (32 * 32 + 16 * 16) * 4
    d = out[info.data_offset : info.data_offset + info.data_size]
    assert struct.unpack_from("<II", d, 32) == (8, 1)  # one extra left (fallback)
    assert vtex.decode(out).getpixel((0, 0)) == (0, 255, 0, 255)


def test_rebuild_rejects_wrong_size():
    with pytest.raises(ValueError):
        vtex.rebuild(make_vtex(), Image.new("RGBA", (10, 10)))


@pytest.mark.parametrize("mode", list(imaging.MODES))
def test_fit_always_exact_size(mode):
    src = Image.new("RGBA", (300, 100), (10, 20, 30, 255))
    for p in (imaging.Placement(mode), imaging.Placement(mode, 2.0, 1.0, -1.0), imaging.Placement(mode, 0.4)):
        assert imaging.fit(src, (280, 380), p).size == (280, 380)


def test_fill_covers_fit_letterboxes():
    src = Image.new("RGBA", (200, 100), (255, 255, 255, 255))
    filled = imaging.fit(src, (100, 100), imaging.Placement("fill"))
    fitted = imaging.fit(src, (100, 100), imaging.Placement("fit"))
    assert filled.getpixel((50, 2))[3] == 255
    assert fitted.getpixel((50, 2))[3] == 0 and fitted.getpixel((50, 50))[3] == 255


def test_vpk_round_trip(tmp_path):
    files = {"panorama/images/heroes/a_card_psd.vtex_c": b"abc", "panorama/images/heroes/b_card_psd.vtex_c": b"abc",
             "portrait_tool/manifest.json": b"{}"}
    out = vpk.pack_vpk(files, tmp_path / "pak01_dir.vpk")
    arc = vpk.VpkArchive(out)
    assert sorted(arc.paths()) == sorted(files)
    assert all(arc.read(p) == b for p, b in files.items())
    a, b = (arc.entries[p.lower()] for p in list(files)[:2])
    assert a.offset == b.offset  # identical blobs stored once


GAMEINFO = """"GameInfo"
{
\tFileSystem
\t{
\t\tSearchPaths
\t\t{
\t\t\tGame_LowViolence\tcitadel_lv
\t\t\tGame\t\t\t\tcitadel
\t\t\tGame\t\t\t\tcore
\t\t}
\t}
\tConVars
\t{
\t\tr_foo 1
\t}
}
"""


def fake_game(tmp_path: Path) -> game.GamePaths:
    paths = game.GamePaths(tmp_path)
    paths.citadel.mkdir(parents=True)
    paths.gameinfo.write_text(GAMEINFO, encoding="utf-8")
    vpk.pack_vpk({"x.txt": b"x"}, paths.pak01)
    return paths


def test_enable_addons_only_touches_search_paths(tmp_path):
    paths = fake_game(tmp_path)
    assert not game.addons_enabled(paths)
    assert game.enable_addons(paths)
    text = paths.gameinfo.read_text()
    assert game.addons_enabled(paths)
    assert text.index("citadel/addons") < text.index("Game\t\t\t\tcitadel\n")
    assert "Mod\t\t\t\tcitadel" in text and "Write\t\t\tcitadel" in text
    assert "r_foo 1" in text
    assert paths.gameinfo_backup.read_text() == GAMEINFO
    assert not game.enable_addons(paths)  # idempotent


def test_install_reuses_own_slot_and_skips_others(tmp_path):
    paths = fake_game(tmp_path)
    paths.addons.mkdir()
    vpk.pack_vpk({"other.txt": b"1"}, paths.addons / "pak01_dir.vpk")
    built = vpk.pack_vpk({game.MARKER: b"{}"}, tmp_path / "built.vpk")
    first = game.install(paths, built)
    assert first.name == "pak02_dir.vpk"
    assert game.install(paths, built) == first
    assert game.uninstall(paths) == first and not first.exists()
    assert (paths.addons / "pak01_dir.vpk").exists()


def test_project_bundle_round_trip(tmp_path):
    img = tmp_path / "me.png"
    Image.new("RGBA", (8, 8), (1, 2, 3, 255)).save(img)
    p = Project()
    p.set("hero_inferno", "card", Replacement(str(img), imaging.Placement("fit", 1.5, 0.2, -0.3)))
    p.set("hero_haze", "small", Replacement(str(img)))
    bundle = tmp_path / "x.dlportraits"
    p.save_bundle(bundle)
    q = Project.load_bundle(bundle, tmp_path / "imgs")
    r = q.get("hero_inferno", "card")
    assert r.placement == imaging.Placement("fit", 1.5, 0.2, -0.3)
    assert Image.open(r.image).getpixel((0, 0)) == (1, 2, 3, 255)
    assert q.count() == 2


# ---- against the real game, when it is installed ----

ROOT = game.find_deadlock_root()


@pytest.mark.skipif(ROOT is None, reason="Deadlock not installed")
def test_real_game_portraits_rebuild():
    from portrait_tool.catalog import Catalog

    cat = Catalog(game.GamePaths(ROOT))
    released = [h for h in cat.heroes if h.released]
    assert len(released) >= 30
    hero = cat.by_key.get("hero_inferno") or released[0]
    for sid, main in hero.images.items():
        if sid == "background":
            continue
        for target in cat.targets(main):
            stock = cat.stock_bytes(target)
            info = vtex.parse(stock)
            out = vtex.rebuild(stock, Image.new("RGBA", (info.width, info.height), (9, 8, 7, 255)))
            if info.fmt == vtex.FMT_BGRA8888:
                assert len(out) == len(stock)
            assert vtex.decode(out).getpixel((0, 0)) == (9, 8, 7, 255)
