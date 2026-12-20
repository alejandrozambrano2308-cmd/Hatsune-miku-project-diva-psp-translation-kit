"""Bitmap font glyph patcher for DIVA 1 (`font01.png` 8x16 and `font12dot_01.png` 6x12)."""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

import numpy as np
from PIL import Image

from .png_psp import parse_png_chunks


def _save_font_exact(idx_arr: np.ndarray, orig_path: Path, out_path: Path) -> int:
    orig_ch = parse_png_chunks(orig_path.read_bytes())
    ihdr = orig_ch[b"IHDR"][0]
    w, h, bd, ct, _cm, _fm, _im = struct.unpack(">IIBBBBB", ihdr)
    if idx_arr.shape != (h, w) or ct != 3 or bd not in (4, 8):
        raise ValueError(f"Unexpected font format in {orig_path.name}")

    if bd == 8:
        scan = b"".join(b"\x00" + idx_arr[y].tobytes() for y in range(h))
    else:
        packed = ((idx_arr[:, 0::2] & 0x0F) << 4) | (idx_arr[:, 1::2] & 0x0F)
        scan = b"".join(b"\x00" + packed[y].tobytes() for y in range(h))

    orig_sz = orig_path.stat().st_size
    comp = zlib.compress(scan, level=6)
    for lvl in (7, 8, 9):
        if len(comp) + 900 < orig_sz:
            break
        comp = zlib.compress(scan, level=lvl)

    def mk(ct_: bytes, dt_: bytes) -> bytes:
        return struct.pack(">I", len(dt_)) + ct_ + dt_ + struct.pack(">I", zlib.crc32(ct_ + dt_) & 0xFFFFFFFF)

    out = bytearray(b"\x89PNG\r\n\x1a\n")
    out += mk(b"IHDR", ihdr)
    if b"sBIT" in orig_ch:
        out += mk(b"sBIT", orig_ch[b"sBIT"][0])
    out += mk(b"PLTE", orig_ch[b"PLTE"][0])
    if b"tRNS" in orig_ch:
        out += mk(b"tRNS", orig_ch[b"tRNS"][0])
    for i in range(0, len(comp), 8192):
        out += mk(b"IDAT", comp[i : i + 8192])
    out += mk(b"IEND", b"")

    out_path.write_bytes(bytes(out))
    return len(out)


def _transparent_idx(orig_path: Path) -> int:
    tr = parse_png_chunks(orig_path.read_bytes()).get(b"tRNS", [b""])[0]
    for i, a in enumerate(tr):
        if a == 0:
            return i
    return 0


def patch_spanish_enie(afs_dir: Path, out_dir: Path) -> None:
    """
    Reference glyph injector adding `ñ` -> 0xA1 and `Ñ` -> 0xA2 (row 1, cols 30-31 in font.txt,
    0 occurrences in vanilla game text) into `0010_font01.png` and `0014_font12dot_01.png`.

    Adapt the cell coordinates and bitmap strokes below to add diacritics for any other language
    (e.g. ç, ã, õ, ğ, ş, ł, ą, é, à, ü, etc.) in the 29 free half-width slots of `font.txt` line 1!
    """
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. font01.png (8x16 cells, index 6 transparent, 7 white fill, 2 dark outline)
    f1_orig = afs_dir / "0010_font01.png"
    arr = np.array(Image.open(f1_orig), dtype=np.uint8)
    tr_idx = _transparent_idx(f1_orig)
    fill_idx, out_idx = 7, 2

    n_cell = arr[16:32, 13 * 8 : 14 * 8].copy()
    N_cell = arr[0:16, 45 * 8 : 46 * 8].copy()

    ny_lo = n_cell.copy()
    ny_lo[0:4, :] = tr_idx
    for y, x, v in [
        (1, 2, out_idx), (1, 3, out_idx),
        (2, 1, out_idx), (2, 2, fill_idx), (2, 3, fill_idx), (2, 4, out_idx), (2, 5, out_idx),
        (3, 1, out_idx), (3, 2, out_idx), (3, 3, out_idx), (3, 4, fill_idx), (3, 5, fill_idx), (3, 6, out_idx),
        (4, 4, out_idx), (4, 5, out_idx),
    ]:
        if ny_lo[y, x] != fill_idx:
            ny_lo[y, x] = v

    ny_hi = np.full((16, 8), tr_idx, dtype=np.uint8)
    ny_hi[4:14, :] = np.array(Image.fromarray(N_cell[2:14, :], mode="P").resize((8, 10), Image.Resampling.NEAREST), dtype=np.uint8)
    ny_hi[14, :] = N_cell[14, :]
    for y, x, v in [
        (0, 2, out_idx), (0, 3, out_idx),
        (1, 1, out_idx), (1, 2, fill_idx), (1, 3, fill_idx), (1, 4, out_idx), (1, 5, out_idx),
        (2, 1, out_idx), (2, 2, out_idx), (2, 3, out_idx), (2, 4, fill_idx), (2, 5, fill_idx), (2, 6, out_idx),
        (3, 4, out_idx), (3, 5, out_idx),
    ]:
        if ny_hi[y, x] != fill_idx:
            ny_hi[y, x] = v

    arr[16:32, 30 * 8 : 31 * 8] = ny_lo
    arr[16:32, 31 * 8 : 32 * 8] = ny_hi
    sz1 = _save_font_exact(arr, f1_orig, out_dir / "0010_font01.png")
    print(f"[OK] 0010_font01.png: {f1_orig.stat().st_size:,} -> {sz1:,} B")

    # 2. font12dot_01.png (6x12 cells, index 0 transparent, 7 white solid, 5 soft white)
    f2_orig = afs_dir / "0014_font12dot_01.png"
    arr2 = np.array(Image.open(f2_orig), dtype=np.uint8)
    tr_idx2 = _transparent_idx(f2_orig)
    fill_idx2, soft_idx2 = 7, 5

    n12 = arr2[12:24, 13 * 6 : 14 * 6].copy()
    N12 = arr2[0:12, 45 * 6 : 46 * 6].copy()

    ny12_lo = n12.copy()
    for y, x, v in [(1, 1, fill_idx2), (1, 2, fill_idx2), (2, 3, fill_idx2), (2, 4, fill_idx2), (2, 2, soft_idx2)]:
        ny12_lo[y, x] = v

    ny12_hi = np.full((12, 6), tr_idx2, dtype=np.uint8)
    ny12_hi[3:10, :] = np.array(Image.fromarray(N12[2:10, :], mode="P").resize((6, 7), Image.Resampling.NEAREST), dtype=np.uint8)
    for y, x, v in [(0, 1, fill_idx2), (0, 2, fill_idx2), (1, 3, fill_idx2), (1, 4, fill_idx2), (1, 2, soft_idx2)]:
        ny12_hi[y, x] = v

    arr2[12:24, 30 * 6 : 31 * 6] = ny12_lo
    arr2[12:24, 31 * 6 : 32 * 6] = ny12_hi
    sz2 = _save_font_exact(arr2, f2_orig, out_dir / "0014_font12dot_01.png")
    print(f"[OK] 0014_font12dot_01.png: {f2_orig.stat().st_size:,} -> {sz2:,} B")
