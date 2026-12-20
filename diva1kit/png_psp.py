"""PSP/Dingo-compatible indexed PNG encoder, tRNS validator, and 4-bit logo optimizer."""

from __future__ import annotations

import io
import struct
import zlib
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image


def parse_png_chunks(data: bytes) -> Dict[bytes, List[bytes]]:
    """Parse raw PNG bytes into a dict mapping chunk type -> list of payloads."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Invalid PNG signature")
    pos = 8
    chunks: Dict[bytes, List[bytes]] = {}
    while pos < len(data) - 8:
        ln = struct.unpack_from(">I", data, pos)[0]
        ct = data[pos + 4 : pos + 8]
        payload = data[pos + 8 : pos + 8 + ln]
        chunks.setdefault(ct, []).append(payload)
        pos += 12 + ln
    return chunks


def _mk_chunk(ct: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(ct + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + ct + payload + struct.pack(">I", crc)


def png_trns_info(data: bytes) -> Tuple[bool, bool]:
    """Return (is_indexed_color_type_3, has_alpha_zero_in_tRNS)."""
    ch = parse_png_chunks(data)
    ihdr = ch[b"IHDR"][0]
    is_idx = ihdr[9] == 3
    trns = ch.get(b"tRNS", [b""])[0]
    has_tz = any(b == 0 for b in trns)
    return is_idx, has_tz


def _encode_indexed_candidate(
    rgba: Image.Image,
    orig_ch: Dict[bytes, List[bytes]],
    orig_sz: int,
    n_colors: int,
    method: int,
    orig_has_sbit: bool,
    orig_has_trns: bool,
    orig_has_tz: bool,
) -> bytes:
    w, h = rgba.size
    has_transparent_px = bool((np.array(rgba, dtype=np.uint8)[:, :, 3] == 0).any())
    src_for_q = rgba if (method == Image.Quantize.FASTOCTREE or has_transparent_px) else rgba.convert("RGB")
    q = src_for_q.quantize(colors=n_colors, method=method, dither=Image.Dither.NONE)
    pbuf = io.BytesIO()
    q.save(pbuf, format="PNG", optimize=True, compress_level=9)
    pch = parse_png_chunks(pbuf.getvalue())

    plte = bytearray(pch[b"PLTE"][0])
    trns = bytearray(pch.get(b"tRNS", [b"\xff" * (len(plte) // 3)])[0])
    if len(trns) < len(plte) // 3:
        trns.extend(b"\xff" * (len(plte) // 3 - len(trns)))

    idx = np.array(q, dtype=np.uint8)
    alpha = np.array(rgba, dtype=np.uint8)[:, :, 3]

    if orig_has_tz:
        tz_indices = [i for i, a in enumerate(trns) if a == 0]
        if tz_indices:
            tz_idx = tz_indices[0]
        elif len(plte) // 3 < 256:
            tz_idx = len(plte) // 3
            plte.extend(b"\x00\x00\x00")
            trns.append(0)
        else:
            raise RuntimeError("Could not reserve transparent index (all 256 palette slots opaque)")
        idx[alpha == 0] = tz_idx

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 3, 0, 0, 0)
    raw_scan = b"".join(b"\x00" + idx[y].tobytes() for y in range(h))

    best: Optional[bytes] = None
    for lvl in (6, 9):
        comp = zlib.compress(raw_scan, level=lvl)
        out = bytearray(b"\x89PNG\r\n\x1a\n")
        out += _mk_chunk(b"IHDR", ihdr)
        if orig_has_sbit:
            out += _mk_chunk(b"sBIT", orig_ch[b"sBIT"][0])
        out += _mk_chunk(b"PLTE", bytes(plte))
        if orig_has_trns:
            out += _mk_chunk(b"tRNS", bytes(trns))
        for i in range(0, len(comp), 8192):
            out += _mk_chunk(b"IDAT", comp[i : i + 8192])
        out += _mk_chunk(b"IEND", b"")
        cand = bytes(out)
        if best is None or len(cand) < len(best):
            best = cand
        if len(cand) <= orig_sz:
            break
    assert best is not None
    return best


def save_psp_indexed_png(
    orig_png_path: Path,
    rgba_img: Image.Image,
    out_path: Path,
    max_colors: Optional[int] = None,
    auto_fit: bool = True,
) -> Tuple[int, int]:
    """
    Save an RGBA image as a PSP-compatible indexed PNG matching the original's chunk layout:
      IHDR -> sBIT (if original had it) -> PLTE -> tRNS (if original had it) -> IDAT (8 KB) -> IEND

    Key bug workaround learned during DIVA 1 testing:
      Pillow's `quantize(FASTOCTREE)` can leave `q.info["transparency"]` empty, turning
      every tRNS entry into 255 and rendering black boxes in-game. This helper extracts
      PLTE/tRNS directly from Pillow's encoded PNG stream AND explicitly reserves one
      palette index with alpha == 0 whenever the original image had transparency.

    When `auto_fit=True` and `max_colors is None`, steps down palette size automatically
    until the file fits strictly within `orig_size` (preserving TOC intactness).
    """
    orig_bytes = orig_png_path.read_bytes()
    orig_sz = len(orig_bytes)
    orig_ch = parse_png_chunks(orig_bytes)
    w, h, _bd, orig_ct, _cm, _fm, _im = struct.unpack(">IIBBBBB", orig_ch[b"IHDR"][0])
    if rgba_img.size != (w, h):
        raise ValueError(f"Size mismatch for {orig_png_path.name}: {rgba_img.size} != {(w, h)}")

    orig_has_sbit = b"sBIT" in orig_ch
    orig_has_trns = b"tRNS" in orig_ch
    _, orig_has_tz = png_trns_info(orig_bytes)

    if orig_ct != 3:
        buf = io.BytesIO()
        mode = "RGBA" if orig_ct == 6 else "RGB"
        rgba_img.convert(mode).save(buf, format="PNG", optimize=True, compress_level=9)
        data = buf.getvalue()
        out_path.write_bytes(data)
        return orig_sz, len(data)

    rgba = rgba_img.convert("RGBA")
    cap = 255 if orig_has_tz else 256
    has_transparent_px = bool((np.array(rgba, dtype=np.uint8)[:, :, 3] == 0).any())
    methods = [Image.Quantize.FASTOCTREE] if has_transparent_px else [Image.Quantize.MAXCOVERAGE, Image.Quantize.FASTOCTREE]

    if max_colors is not None:
        color_steps = [max(2, min(cap, max_colors))]
    elif auto_fit:
        color_steps = [c for c in (cap, 224, 192, 160, 128, 96, 64, 48, 32) if c <= cap]
    else:
        color_steps = [cap]

    best: Optional[bytes] = None
    for n_col in color_steps:
        for method in methods:
            cand = _encode_indexed_candidate(
                rgba, orig_ch, orig_sz, n_col, method, orig_has_sbit, orig_has_trns, orig_has_tz
            )
            if best is None or len(cand) < len(best):
                best = cand
            if len(cand) <= orig_sz:
                out_path.write_bytes(cand)
                return orig_sz, len(cand)

    assert best is not None
    out_path.write_bytes(best)
    return orig_sz, len(best)


def find_matching_atlas_txt(orig_png_path: Path) -> Optional[Path]:
    """Find paired `<idx-1>_*_log.txt` or `<idx-1>_*.txt` descriptor next to an extracted AFS PNG."""
    parts = orig_png_path.name.split("_", 1)
    if not parts[0].isdigit():
        return None
    prev_idx = int(parts[0]) - 1
    if prev_idx < 0:
        return None
    matches = sorted(orig_png_path.parent.glob(f"{prev_idx:04d}_*.txt"))
    return matches[0] if matches else None


def make_editable_template(
    orig_png_path: Path,
    out_dir: Path,
    blank: bool = False,
    with_guide: bool = True,
) -> Dict[str, object]:
    """
    Create an unlocked 32-bit RGBA PNG template ready for Photoshop / GIMP / Krita:
      - If `blank=False`: exact original texture converted from Indexed (P) -> RGBA (real alpha,
        no locked color palette so layers, text, and soft brushes work immediately).
      - If `blank=True`: empty transparent RGBA canvas (or pure white if original had no alpha)
        at exact `W x H` dimensions.
      - If `with_guide=True` and a matching `*_log.txt` atlas exists in the same folder:
        writes `<stem>_guide.png` drawing safe sprite bounding boxes & labels as a reference layer!
    """
    from PIL import ImageDraw

    orig_bytes = orig_png_path.read_bytes()
    orig_ch = parse_png_chunks(orig_bytes)
    w, h, _bd, orig_ct, _cm, _fm, _im = struct.unpack(">IIBBBBB", orig_ch[b"IHDR"][0])
    _, orig_has_tz = png_trns_info(orig_bytes)
    uses_alpha = orig_ct == 6 or orig_has_tz

    out_dir.mkdir(parents=True, exist_ok=True)
    orig_rgba = Image.open(orig_png_path).convert("RGBA")

    if blank:
        fill = (0, 0, 0, 0) if uses_alpha else (255, 255, 255, 255)
        tpl = Image.new("RGBA", (w, h), fill)
        tpl_path = out_dir / f"{orig_png_path.stem}_blank_RGBA.png"
    else:
        tpl = orig_rgba
        tpl_path = out_dir / f"{orig_png_path.stem}_editable_RGBA.png"
    tpl.save(tpl_path, format="PNG")

    result: Dict[str, object] = {
        "template": tpl_path,
        "width": w,
        "height": h,
        "orig_size": len(orig_bytes),
        "orig_color_type": orig_ct,
        "uses_transparency": uses_alpha,
        "guide": None,
        "sprites": 0,
    }

    if with_guide:
        txt_path = find_matching_atlas_txt(orig_png_path)
        if txt_path:
            lines = [ln.strip() for ln in txt_path.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
            # Format: <png>, <w * h>, <count>, <name x y w h>...
            guide = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            if not blank:
                # Subtle dimmed backdrop so cyan sprite boxes pop clearly
                backdrop = Image.new("RGBA", (w, h), (0, 0, 0, 96))
                guide = Image.alpha_composite(orig_rgba, backdrop)
            draw = ImageDraw.Draw(guide)
            sp_count = 0
            for ln in lines[3:]:
                toks = ln.split()
                if len(toks) < 5:
                    continue
                sname = toks[0]
                try:
                    sx, sy, sw, sh = int(toks[1]), int(toks[2]), int(toks[3]), int(toks[4])
                except ValueError:
                    continue
                if sw <= 0 or sh <= 0:
                    continue
                color = (0, 235, 255, 220) if sp_count % 2 == 0 else (255, 110, 220, 220)
                draw.rectangle([sx, sy, sx + sw - 1, sy + sh - 1], outline=color, width=1)
                if sw >= 36 and sh >= 12:
                    draw.text((sx + 2, sy + 1), sname.replace(".png", "")[:14], fill=(255, 255, 255, 230))
                sp_count += 1
            if sp_count > 0:
                guide_path = out_dir / f"{orig_png_path.stem}_guide.png"
                guide.save(guide_path, format="PNG")
                result["guide"] = guide_path
                result["sprites"] = sp_count

    return result


def save_4bit_curated_logo_png(
    src_img: Image.Image,
    out_path: Path,
    art_split_x: int = 196,
    white_thr: int = 235,
    text_lum_thr: int = 140,
    anchor_colors: Optional[List[Tuple[int, int, int]]] = None,
    despeckle_passes: Tuple[int, ...] = (1, 2),
) -> bytes:
    """
    Pack a full-color logo/credits illustration (e.g. 512x512 opaque `0027_logo_SEGA.png`)
    into a vibrant 16-color 4-bit indexed PSP PNG (`<= ~9 KB` on white backgrounds).

    Why this exists:
      Standard 8-color quantizers often waste 2-3 palette slots on near-white noise
      (`#FFFCFC`, `#FFFEFC`), crushing actual artwork into ~5 muted colors. This routine:
        1. Snaps near-white background noise to pure `#FFFFFF` (huge IDAT savings).
        2. Optionally snaps dark text right of `art_split_x` to crisp black/white.
        3. Runs saturation-weighted k-means seeded with optional anchor RGB colors.
        4. Removes isolated 1-pixel speckles in the art region (`despeckle_passes`).
        5. Packs 4-bit pixels (2 px/byte) with best PNG filter & 8 KB IDAT chunks + sBIT.
    """
    c = np.array(src_img.convert("RGB"), dtype=np.uint8).copy()
    h, w, _ = c.shape
    if w % 2 != 0:
        raise ValueError("Image width must be even for 4-bit packing")

    wmask = (c[:, :, 0] >= white_thr) & (c[:, :, 1] >= white_thr) & (c[:, :, 2] >= white_thr)
    c[wmask] = [255, 255, 255]

    if 0 < art_split_x < w:
        txt = c[:, art_split_x:, :]
        lum = txt.mean(axis=2)
        txt[lum < text_lum_thr] = [10, 5, 5]
        txt[lum >= text_lum_thr] = [255, 255, 255]
        c[:, art_split_x:, :] = txt
        art = c[:, :art_split_x, :].reshape(-1, 3)
    else:
        art = c.reshape(-1, 3)

    amask = ~((art[:, 0] == 255) & (art[:, 1] == 255) & (art[:, 2] == 255))
    pts = art[amask].astype(np.float32)
    fixed_list = [(10, 5, 5)] + list(anchor_colors or [])
    if len(fixed_list) > 15:
        raise ValueError("At most 15 fixed/anchor colors fit in a 16-color palette (index 0 = white)")
    fixed = np.array(fixed_list, dtype=np.float32)
    k_free = 15 - len(fixed_list)

    if k_free > 0 and len(pts) > 0:
        rng = np.random.default_rng(11)
        sat = (pts.max(axis=1) - pts.min(axis=1)) / 255.0
        wt = 1.0 + 2.0 * sat
        centers = [pts[rng.integers(len(pts))]]
        for _ in range(k_free - 1):
            all_c = np.vstack([fixed, np.array(centers)])
            d2 = np.min([np.sum((pts - cc) ** 2, axis=1) for cc in all_c], axis=0) * wt
            s = d2.sum()
            probs = d2 / s if s > 0 else None
            centers.append(pts[rng.choice(len(pts), p=probs)])
        centers_arr = np.array(centers, dtype=np.float32)
        for _ in range(35):
            all_c = np.vstack([fixed, centers_arr])
            lab = np.argmin(np.sum((pts[:, None, :] - all_c[None, :, :]) ** 2, axis=2), axis=1)
            for j in range(k_free):
                m = lab == (j + len(fixed_list))
                if np.any(m):
                    centers_arr[j] = pts[m].mean(axis=0)
        pal_rest = np.vstack([fixed, centers_arr])
    else:
        pal_rest = fixed

    pal16 = [(255, 255, 255)] + [
        tuple(int(v) for v in np.clip(np.round(row), 0, 255)) for row in pal_rest
    ]
    while len(pal16) < 16:
        pal16.append((255, 255, 255))

    pal_arr = np.array(pal16, dtype=np.float32)
    w_rgb = np.array([2.0, 4.0, 3.0], dtype=np.float32)
    flat = c.reshape(-1, 3).astype(np.float32)
    idx = np.argmin(np.sum(((flat[:, None, :] - pal_arr[None, :, :]) ** 2) * w_rgb[None, None, :], axis=2), axis=1)
    idx = idx.reshape(h, w).astype(np.uint8)
    idx[(c[:, :, 0] == 255) & (c[:, :, 1] == 255) & (c[:, :, 2] == 255)] = 0
    if 0 < art_split_x < w:
        idx[:, art_split_x:] = np.where(c[:, art_split_x:, 0] < text_lum_thr, 1, 0)

    art_end = art_split_x - 1 if 0 < art_split_x < w else w - 1
    for min_nb in despeckle_passes:
        res = idx.copy()
        sub = idx[1:-1, 1:art_end]
        n_up = idx[:-2, 1:art_end]
        n_dn = idx[2:, 1:art_end]
        n_lt = idx[1:-1, : art_end - 1]
        n_rt = idx[1:-1, 2 : art_end + 1]
        same = (sub == n_up).astype(int) + (sub == n_dn).astype(int) + (sub == n_lt).astype(int) + (sub == n_rt).astype(int)
        repl = np.where(n_lt == n_rt, n_lt, np.where(n_up == n_dn, n_up, n_lt))
        sub_out = res[1:-1, 1:art_end]
        sub_out[same < min_nb] = repl[same < min_nb]
        idx = res

    packed = ((idx[:, 0::2] & 0xF) << 4) | (idx[:, 1::2] & 0xF)
    stride = packed.shape[1]
    prev_x = np.concatenate([np.zeros((h, 1), dtype=np.uint8), packed[:, :-1]], axis=1)
    prev_y = np.concatenate([np.zeros((1, stride), dtype=np.uint8), packed[:-1, :]], axis=0)
    a_ = prev_x.astype(np.int16)
    b_ = prev_y.astype(np.int16)
    c_ = np.concatenate([np.zeros((1, stride), dtype=np.uint8), prev_x[:-1, :]], axis=0).astype(np.int16)
    p = a_ + b_ - c_
    pa, pb, pc = np.abs(p - a_), np.abs(p - b_), np.abs(p - c_)
    pr = np.where((pa <= pb) & (pa <= pc), a_, np.where(pb <= pc, b_, c_)).astype(np.uint8)
    avg = ((a_ + b_) >> 1).astype(np.uint8)

    ihdr = struct.pack(">IIBBBBB", w, h, 4, 3, 0, 0, 0)
    plte = bytes(ch for rgb in pal16 for ch in rgb)
    best_png: Optional[bytes] = None
    for fid, mat in (
        (0, packed),
        (1, (packed - prev_x).astype(np.uint8)),
        (2, (packed - prev_y).astype(np.uint8)),
        (3, (packed - avg).astype(np.uint8)),
        (4, (packed - pr).astype(np.uint8)),
    ):
        raw = np.concatenate([np.full((h, 1), fid, dtype=np.uint8), mat], axis=1).tobytes()
        comp = zlib.compress(raw, 9)
        out = bytearray(b"\x89PNG\r\n\x1a\n")
        out += _mk_chunk(b"IHDR", ihdr)
        out += _mk_chunk(b"sBIT", b"\x08\x08\x08")
        out += _mk_chunk(b"PLTE", plte)
        for i in range(0, len(comp), 8192):
            out += _mk_chunk(b"IDAT", comp[i : i + 8192])
        out += _mk_chunk(b"IEND", b"")
        png = bytes(out)
        if best_png is None or len(png) < len(best_png):
            best_png = png

    assert best_png is not None
    out_path.write_bytes(best_png)
    return best_png
