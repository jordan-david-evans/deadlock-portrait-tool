"""Read and rewrite Source 2 texture files (.vtex_c) used by Panorama portraits.

A replacement is built by keeping the stock file's resource container (RED2 block,
DATA header, fallback data) and swapping in new uncompressed BGRA8888 pixels at the
stock width/height. This matches what the game ships for almost every portrait, so
the game sees the same size, flags and mip count it expects.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

from PIL import Image

FMT_DXT1 = 1
FMT_DXT5 = 2
FMT_RGBA8888 = 4
FMT_PNG_RGBA8888 = 16
FMT_PNG_DXT5 = 18
FMT_BC7 = 20
FMT_BGRA8888 = 28

EXTRA_COMPRESSED_MIP_SIZE = 3

_HEADER = struct.Struct("<HH4fHHHBBIII")  # 40 bytes


@dataclass
class VtexInfo:
    width: int
    height: int
    depth: int
    fmt: int
    mips: int
    flags: int
    data_offset: int  # absolute offset of the DATA block
    data_size: int
    data_entry_pos: int  # absolute position of the DATA block-table entry
    file_size_field: int


def _blocks(raw: bytes) -> list[tuple[str, int, int, int]]:
    """Return [(type, absolute_offset, size, table_entry_pos)]."""
    _file_size, _hver, _tver, block_off, count = struct.unpack_from("<IHHII", raw, 0)
    base = 8 + block_off
    out = []
    for i in range(count):
        pos = base + i * 12
        btype = raw[pos : pos + 4].decode("ascii", errors="replace")
        rel, size = struct.unpack_from("<II", raw, pos + 4)
        out.append((btype, pos + 4 + rel, size, pos))
    return out


def parse(raw: bytes) -> VtexInfo:
    blocks = _blocks(raw)
    data = next((b for b in blocks if b[0] == "DATA"), None)
    if data is None or data[2] < _HEADER.size:
        raise ValueError("not a texture (no DATA block)")
    _, off, size, entry_pos = data
    _ver, flags, *_refl, w, h, depth, fmt, mips, _picmip, _exoff, _excnt = _HEADER.unpack_from(raw, off)
    return VtexInfo(w, h, depth, fmt, mips, flags, off, size, entry_pos, struct.unpack_from("<I", raw, 0)[0])


def _mip_size(fmt: int, w: int, h: int) -> int:
    if fmt in (FMT_RGBA8888, FMT_BGRA8888):
        return w * h * 4
    bw, bh = max(1, (w + 3) // 4), max(1, (h + 3) // 4)
    if fmt == FMT_DXT1:
        return bw * bh * 8
    if fmt in (FMT_DXT5, FMT_BC7):
        return bw * bh * 16
    raise ValueError(f"unsupported texture format {fmt}")


def decode(raw: bytes) -> Image.Image:
    """Decode the largest mip to an RGBA image (for previews)."""
    info = parse(raw)
    pix = raw[info.data_offset + info.data_size :]
    w, h = info.width, info.height
    if info.fmt in (FMT_PNG_RGBA8888, FMT_PNG_DXT5) and b"\x89PNG" in pix[:16]:
        import io

        return Image.open(io.BytesIO(pix[pix.index(b"\x89PNG") :])).convert("RGBA")
    size = _mip_size(info.fmt, w, h)
    if len(pix) < size:
        raise ValueError("texture pixel data is truncated or compressed")
    mip0 = pix[-size:]  # mips are stored smallest first
    if info.fmt == FMT_BGRA8888:
        return Image.frombytes("RGBA", (w, h), mip0, "raw", "BGRA")
    if info.fmt == FMT_RGBA8888:
        return Image.frombytes("RGBA", (w, h), mip0)
    bcn = {FMT_DXT1: 1, FMT_DXT5: 3, FMT_BC7: 7}[info.fmt]
    return Image.frombytes("RGBA", (w, h), mip0, "bcn", bcn)


def build_mips(img: Image.Image, mips: int) -> bytes:
    """BGRA8888 pixel data, smallest mip first, for an image already at full size."""
    img = img.convert("RGBA")
    w, h = img.size
    levels = []
    for i in range(mips):
        size = (max(1, w >> i), max(1, h >> i))
        lvl = img if i == 0 else img.resize(size, Image.Resampling.LANCZOS)
        levels.append(lvl.tobytes("raw", "BGRA"))
    return b"".join(reversed(levels))


def rebuild(stock: bytes, img: Image.Image) -> bytes:
    """Return a new .vtex_c: stock container + `img` as BGRA8888 at the stock size."""
    info = parse(stock)
    if info.depth != 1:
        raise ValueError("cubemaps and volume textures are not supported")
    if info.data_offset + info.data_size != info.file_size_field:
        raise ValueError("unexpected texture layout (DATA is not the last block)")
    if img.size != (info.width, info.height):
        raise ValueError(f"image is {img.size}, expected {(info.width, info.height)}")

    data = bytearray(stock[info.data_offset : info.data_offset + info.data_size])
    header = list(_HEADER.unpack_from(data, 0))
    # header: ver, flags, r, g, b, a, w, h, depth, fmt, mips, picmip, extra_off, extra_cnt
    extra_off, extra_cnt = header[12], header[13]

    # Collect extra-data entries, dropping per-mip compression info (we write raw pixels).
    table = 32 + extra_off
    extras = []
    for i in range(extra_cnt):
        pos = table + i * 12
        etype, rel, size = struct.unpack_from("<III", data, pos)
        start = pos + 4 + rel
        if etype != EXTRA_COMPRESSED_MIP_SIZE:
            extras.append((etype, bytes(data[start : start + size])))

    avg = img.convert("RGBA").resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))
    header[2:6] = [c / 255.0 for c in avg]
    header[9] = FMT_BGRA8888
    header[12] = 8 if extras else 0
    header[13] = len(extras)
    new_data = bytearray(_HEADER.pack(*header))
    # Extra table sits right after the 40-byte header; payloads follow the table.
    payload_pos = len(new_data) + 12 * len(extras)
    payloads = b""
    for i, (etype, blob) in enumerate(extras):
        entry_pos = len(new_data) + i * 12
        rel = payload_pos + len(payloads) - (entry_pos + 4)
        new_data += struct.pack("<III", etype, rel, len(blob))
        payloads += blob
    new_data += payloads

    out = bytearray(stock[: info.data_offset]) + new_data
    struct.pack_into("<I", out, 0, len(out))  # file size field = end of DATA block
    struct.pack_into("<I", out, info.data_entry_pos + 8, len(new_data))
    return bytes(out) + build_mips(img, info.mips)
