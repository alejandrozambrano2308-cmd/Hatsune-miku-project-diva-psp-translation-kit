"""Minimal pure-Python ISO9660 file locator for PSP UMD/PSN images."""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Dict, List, Optional, Tuple

SECTOR_SIZE = 2048


def list_iso_files(iso_path: Path) -> List[Tuple[int, int, str]]:
    """Return sorted list of (lba, size_bytes, path) for all files in the ISO."""
    files: List[Tuple[int, int, str]] = []
    with open(iso_path, "rb") as f:
        f.seek(16 * SECTOR_SIZE)
        pvd = f.read(SECTOR_SIZE)
        if pvd[1:6] != b"CD001":
            raise ValueError(f"Not a valid ISO9660 image: {iso_path}")
        root_rec = pvd[156:190]
        root_lba = struct.unpack_from("<I", root_rec, 2)[0]
        root_size = struct.unpack_from("<I", root_rec, 10)[0]

        def walk(lba: int, size: int, prefix: str) -> None:
            f.seek(lba * SECTOR_SIZE)
            raw = f.read(size)
            pos = 0
            while pos < len(raw):
                rec_len = raw[pos]
                if rec_len == 0:
                    nxt = ((pos // SECTOR_SIZE) + 1) * SECTOR_SIZE
                    if nxt >= len(raw):
                        break
                    pos = nxt
                    continue
                rec = raw[pos : pos + rec_len]
                pos += rec_len
                if len(rec) < 33:
                    continue
                ext_lba = struct.unpack_from("<I", rec, 2)[0]
                data_len = struct.unpack_from("<I", rec, 10)[0]
                flags = rec[25]
                id_len = rec[32]
                raw_id = rec[33 : 33 + id_len]
                if raw_id in (b"\x00", b"\x01"):
                    continue
                name = raw_id.decode("ascii", errors="replace").split(";", 1)[0]
                full = f"{prefix}/{name}" if prefix else name
                if flags & 0x02:
                    walk(ext_lba, data_len, full)
                else:
                    files.append((ext_lba, data_len, full))

        walk(root_lba, root_size, "")
    files.sort()
    return files


def find_iso_file(iso_path: Path, target_path: str) -> Tuple[int, int]:
    """Return (lba, size_bytes) for a case-insensitive ISO path."""
    target_upper = target_path.upper().strip("/")
    for lba, size, path in list_iso_files(iso_path):
        if path.upper() == target_upper:
            return lba, size
    raise FileNotFoundError(f"Path not found in ISO: {target_path}")


def read_iso_file(iso_path: Path, target_path: str) -> bytes:
    """Read raw contents of a file inside the ISO."""
    lba, size = find_iso_file(iso_path, target_path)
    with open(iso_path, "rb") as f:
        f.seek(lba * SECTOR_SIZE)
        return f.read(size)


def check_iso_gaps(iso_path: Path) -> Dict[str, int]:
    """Return trailing free byte gaps after each AFS container (diagnostic)."""
    files = list_iso_files(iso_path)
    with open(iso_path, "rb") as f:
        f.seek(16 * SECTOR_SIZE)
        pvd = f.read(SECTOR_SIZE)
        vol_space = struct.unpack_from("<I", pvd, 80)[0]
    gaps: Dict[str, int] = {}
    for i, (lba, sz, path) in enumerate(files):
        if path.lower().endswith(".afs"):
            end_lba = lba + (sz + SECTOR_SIZE - 1) // SECTOR_SIZE
            nxt_lba = files[i + 1][0] if i + 1 < len(files) else vol_space
            gaps[path] = max(0, (nxt_lba - end_lba) * SECTOR_SIZE)
    return gaps
