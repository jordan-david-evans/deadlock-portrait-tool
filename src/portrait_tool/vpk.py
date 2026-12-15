"""Minimal Valve VPK v1/v2 reader and single-file VPK v2 writer (pure Python)."""
from __future__ import annotations

import hashlib
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

SIGNATURE = 0x55AA1234
INLINE_ARCHIVE = 0x7FFF
TERMINATOR = 0xFFFF


@dataclass
class VpkEntry:
    path: str
    crc32: int
    preload: bytes
    archive_index: int
    offset: int
    length: int


def _cstr(buf: bytes, pos: int) -> tuple[str, int]:
    end = buf.index(b"\x00", pos)
    return buf[pos:end].decode("utf-8", errors="replace"), end + 1


def parse_vpk_dir(path: str | Path) -> tuple[int, int, list[VpkEntry]]:
    """Return (version, data_section_offset, entries) for a *_dir.vpk or single-file VPK."""
    p = Path(path)
    with p.open("rb") as f:
        head = f.read(28)
        sig, version, tree_size = struct.unpack_from("<III", head, 0)
        if sig != SIGNATURE:
            raise ValueError(f"Not a VPK file: {p}")
        header_size = {1: 12, 2: 28}.get(version)
        if header_size is None:
            raise ValueError(f"Unsupported VPK version {version}: {p}")
        f.seek(header_size)
        data = f.read(tree_size)

    pos, entries = 0, []
    while pos < len(data):
        ext, pos = _cstr(data, pos)
        if not ext:
            break
        while True:
            directory, pos = _cstr(data, pos)
            if not directory:
                break
            while True:
                name, pos = _cstr(data, pos)
                if not name:
                    break
                crc, pre_len, arch, off, length, term = struct.unpack_from("<IHHIIH", data, pos)
                if term != TERMINATOR:
                    raise ValueError(f"Corrupt VPK entry in {p}")
                pos += 18
                preload = data[pos : pos + pre_len]
                pos += pre_len
                filename = name if ext == " " else f"{name}.{ext}"
                full = filename if directory == " " else f"{directory}/{filename}"
                entries.append(VpkEntry(full, crc, preload, arch, off, length))
    return version, header_size + tree_size, entries


class VpkArchive:
    """Read-only access to a VPK, parsing the directory tree once."""

    def __init__(self, dir_path: str | Path):
        self.path = Path(dir_path)
        _, self._data_offset, entries = parse_vpk_dir(self.path)
        self.entries = {e.path.lower(): e for e in entries}

    def __contains__(self, entry_path: str) -> bool:
        return entry_path.lower() in self.entries

    def paths(self) -> list[str]:
        return [e.path for e in self.entries.values()]

    def _archive_file(self, index: int) -> Path:
        stem = self.path.stem
        prefix = stem[:-4] if stem.endswith("_dir") else stem
        return self.path.parent / f"{prefix}_{index:03d}.vpk"

    def read(self, entry_path: str) -> bytes:
        e = self.entries.get(entry_path.replace("\\", "/").lower())
        if e is None:
            raise FileNotFoundError(f"{entry_path} is not in {self.path}")
        if e.length == 0:
            return e.preload
        if e.archive_index == INLINE_ARCHIVE:
            src, offset = self.path, self._data_offset + e.offset
        else:
            src, offset = self._archive_file(e.archive_index), e.offset
        with src.open("rb") as f:
            f.seek(offset)
            return e.preload + f.read(e.length)


def pack_vpk(files: dict[str, bytes], output: str | Path) -> Path:
    """Write {path: bytes} as one self-contained VPK v2 file. Identical blobs are stored once."""
    out = Path(output)
    out.parent.mkdir(parents=True, exist_ok=True)

    offsets: dict[bytes, int] = {}
    chunks: list[bytes] = []
    cursor = 0
    tree: dict[str, dict[str, list[tuple[str, int, int, int]]]] = {}

    for raw_path, content in files.items():
        norm = raw_path.replace("\\", "/").strip("/")
        directory, filename = norm.rsplit("/", 1) if "/" in norm else (" ", norm)
        name, ext = filename.rsplit(".", 1) if "." in filename else (filename, " ")
        digest = hashlib.sha256(content).digest()
        if digest not in offsets:
            offsets[digest] = cursor
            chunks.append(content)
            cursor += len(content)
        crc = zlib.crc32(content) & 0xFFFFFFFF
        tree.setdefault(ext, {}).setdefault(directory, []).append((name, crc, offsets[digest], len(content)))

    buf = bytearray()
    for ext in sorted(tree):
        buf += ext.encode() + b"\x00"
        for directory in sorted(tree[ext]):
            buf += directory.encode() + b"\x00"
            for name, crc, off, length in sorted(tree[ext][directory]):
                buf += name.encode() + b"\x00"
                buf += struct.pack("<IHHIIH", crc, 0, INLINE_ARCHIVE, off, length, TERMINATOR)
            buf += b"\x00"
        buf += b"\x00"
    buf += b"\x00"

    tree_bytes = bytes(buf)
    body = b"".join(chunks)
    header = struct.pack("<7I", SIGNATURE, 2, len(tree_bytes), len(body), 0, 48, 0)
    tree_md5 = hashlib.md5(tree_bytes).digest()
    arch_md5 = hashlib.md5(b"").digest()
    whole_md5 = hashlib.md5(header + tree_bytes + body + tree_md5 + arch_md5).digest()

    tmp = out.with_suffix(out.suffix + ".tmp")
    with tmp.open("wb") as f:
        f.write(header)
        f.write(tree_bytes)
        f.write(body)
        f.write(tree_md5 + arch_md5 + whole_md5)
    tmp.replace(out)
    return out
