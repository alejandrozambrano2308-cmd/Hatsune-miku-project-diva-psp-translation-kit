"""Pure-Python CRI AFS reader and filename-table parser for DivaDataList.afs."""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, List

from .iso9660 import SECTOR_SIZE, find_iso_file

SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._\-]+")


@dataclass(frozen=True)
class AfsEntry:
    index: int
    offset: int
    size: int
    name: str
    slot_capacity: int


def sanitize_filename(name: str, fallback: str) -> str:
    clean = SAFE_NAME_RE.sub("_", name).strip("._")
    return clean if clean else fallback


def read_afs_toc(stream: BinaryIO, afs_base: int) -> List[AfsEntry]:
    """Read AFS header, (offset, size) TOC, and optional 48-byte filename directory."""
    stream.seek(afs_base)
    header = stream.read(8)
    magic, count = struct.unpack("<4sI", header)
    if magic != b"AFS\x00":
        raise ValueError(f"Invalid AFS magic at 0x{afs_base:X}: {magic!r}")

    toc_raw = stream.read(count * 8)
    raw_entries = [struct.unpack_from("<II", toc_raw, i * 8) for i in range(count)]

    dir_off, dir_sz = struct.unpack("<II", stream.read(8))
    names: List[str] = []
    if dir_off and dir_sz >= count * 48:
        stream.seek(afs_base + dir_off)
        fnd = stream.read(dir_sz)
        for i in range(count):
            nm = fnd[i * 48 : i * 48 + 32].split(b"\x00", 1)[0].decode("ascii", errors="replace")
            names.append(nm)
    else:
        names = [f"entry_{i:04d}.bin" for i in range(count)]

    entries: List[AfsEntry] = []
    for i, (off, sz) in enumerate(raw_entries):
        nxt = raw_entries[i + 1][0] if i + 1 < count else (dir_off if dir_off > off else off + sz)
        entries.append(
            AfsEntry(
                index=i,
                offset=off,
                size=sz,
                name=names[i],
                slot_capacity=max(sz, nxt - off),
            )
        )
    return entries


def extract_afs_from_iso(
    iso_path: Path,
    afs_iso_path: str,
    out_dir: Path,
    exts: tuple[str, ...] | None = None,
) -> List[AfsEntry]:
    """Extract entries from an AFS archive directly out of an ISO without unpacking the whole AFS."""
    afs_lba, _ = find_iso_file(iso_path, afs_iso_path)
    afs_base = afs_lba * SECTOR_SIZE
    out_dir.mkdir(parents=True, exist_ok=True)
    extracted: List[AfsEntry] = []
    with open(iso_path, "rb") as f:
        entries = read_afs_toc(f, afs_base)
        for e in entries:
            if exts is not None and not e.name.lower().endswith(exts):
                continue
            fname = f"{e.index:04d}_{sanitize_filename(e.name, f'entry_{e.index:04d}.bin')}"
            f.seek(afs_base + e.offset)
            (out_dir / fname).write_bytes(f.read(e.size))
            extracted.append(e)
    return extracted
