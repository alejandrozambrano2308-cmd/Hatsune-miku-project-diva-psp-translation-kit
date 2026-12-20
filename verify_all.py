#!/usr/bin/env python3
"""
Full end-to-end anomaly verifier for Hatsune Miku: Project DIVA (PSP, ULJM05472 v1.01).

Inspects every layer of a translation workspace and pinpoints the exact file, ID,
offset, AFS index, chunk, or mismatch for any anomaly found:
  1. Environment (Python, Pillow, numpy)
  2. Source ISO (ISO9660, PARAM.SFO ID/version, EBOOT.BIN, DivaDataList.afs)
  3. Decrypted EBOOT.BIN (not ~PSP, ELF header, size)
  4. Translated JSONs (schema, duplicate IDs, JP mismatch vs EBOOT, byte overflows,
     PMF/data reference collisions, encoding errors, format tokens, slot overlaps)
  5. Extra config JSON (expected_hex match, byte limits, 10-slot loading animation)
  6. Edited AFS PNGs & XMB PNGs (size <= orig, dimensions, color type, sBIT, tRNS alpha==0)
  7. Compiled output ISO (TOC byte-for-byte intact, .text untouched, SHA-256 read-back)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from diva1kit.afs import read_afs_toc
from diva1kit.eboot import (
    DATA_END,
    FMT_RE,
    LYRICS_START,
    LYRIC_STRIDE,
    TEXT_END,
    collect_code_ref_offsets,
    encode_text,
    is_encrypted_eboot,
    load_charmap,
    patch_eboot,
)
from diva1kit.iso9660 import SECTOR_SIZE, find_iso_file, read_iso_file
from diva1kit.png_psp import parse_png_chunks, png_trns_info

AFS_ISO_PATH = "PSP_GAME/USRDIR/media/afs/DivaDataList.afs"
EBOOT_ISO_PATH = "PSP_GAME/SYSDIR/EBOOT.BIN"
EXPECTED_EBOOT_SIZE = 3_729_344
EXPECTED_AFS_COUNT = 1757


@dataclass
class Finding:
    severity: str  # "ERROR" | "WARN" | "INFO"
    section: str
    location: str
    message: str
    fix: str = ""


@dataclass
class Report:
    findings: List[Finding] = field(default_factory=list)
    stats: Dict[str, object] = field(default_factory=dict)

    def err(self, section: str, location: str, message: str, fix: str = "") -> None:
        self.findings.append(Finding("ERROR", section, location, message, fix))

    def warn(self, section: str, location: str, message: str, fix: str = "") -> None:
        self.findings.append(Finding("WARN", section, location, message, fix))

    def info(self, section: str, location: str, message: str) -> None:
        self.findings.append(Finding("INFO", section, location, message))

    @property
    def error_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "ERROR")

    @property
    def warn_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "WARN")


def _parse_sfo_basic(sfo: bytes) -> Dict[str, str]:
    """Minimal PARAM.SFO parser for DISC_ID / DISC_VERSION verification."""
    out: Dict[str, str] = {}
    if len(sfo) < 20 or sfo[:4] != b"\x00PSF":
        return out
    key_off, data_off, count = struct.unpack_from("<III", sfo, 8)
    for i in range(count):
        base = 20 + i * 16
        if base + 16 > len(sfo):
            break
        kname_off, dfmt, dlen, _dmax, val_off = struct.unpack_from("<HHIII", sfo, base)
        kpos = key_off + kname_off
        kend = sfo.find(b"\x00", kpos)
        if kend == -1:
            continue
        key = sfo[kpos:kend].decode("ascii", errors="replace")
        if dfmt in (0x0204, 0x0004):
            val = sfo[data_off + val_off : data_off + val_off + dlen].split(b"\x00", 1)[0].decode("utf-8", errors="replace")
            out[key] = val
    return out


def check_environment(rep: Report) -> None:
    if sys.version_info < (3, 9):
        rep.warn("ENV", "Python", f"Python {sys.version.split()[0]} detected; 3.9+ recommended.", "Install Python 3.10+.")
    else:
        rep.info("ENV", "Python", f"Python {sys.version.split()[0]} OK")
    for mod in ("PIL", "numpy"):
        try:
            __import__(mod)
            rep.info("ENV", mod, "Installed")
        except ImportError:
            rep.err("ENV", mod, f"Missing dependency: {mod}", "Run: pip install -r requirements.txt")


def check_source_iso(iso_path: Path, rep: Report) -> bool:
    if not iso_path.is_file():
        rep.err("ISO", str(iso_path), "Source ISO file does not exist.", "Select your legal ULJM05472 v1.01 ISO.")
        return False
    try:
        sfo = read_iso_file(iso_path, "PSP_GAME/PARAM.SFO")
        meta = _parse_sfo_basic(sfo)
        disc_id = meta.get("DISC_ID", "UNKNOWN")
        disc_ver = meta.get("DISC_VERSION", "UNKNOWN")
        if disc_id != "ULJM05472":
            rep.warn("ISO", "PARAM.SFO", f"DISC_ID is {disc_id} (expected ULJM05472).", "Offsets in this kit target Japanese Project DIVA 1 (ULJM05472 v1.01).")
        elif disc_ver != "1.01":
            rep.warn("ISO", "PARAM.SFO", f"DISC_VERSION is {disc_ver} (expected 1.01).", "Verify offsets before patching another version.")
        else:
            rep.info("ISO", "PARAM.SFO", f"Verified {disc_id} v{disc_ver}")
    except Exception as exc:
        rep.err("ISO", str(iso_path), f"Failed reading ISO9660/PARAM.SFO: {exc}", "Make sure the file is a valid uncompressed .iso (not .cso).")
        return False

    try:
        _eb_lba, eb_sz = find_iso_file(iso_path, EBOOT_ISO_PATH)
        if eb_sz != EXPECTED_EBOOT_SIZE:
            rep.warn("ISO", EBOOT_ISO_PATH, f"Size is {eb_sz:,} B (expected {EXPECTED_EBOOT_SIZE:,} B).")
        else:
            rep.info("ISO", EBOOT_ISO_PATH, f"Found ({eb_sz:,} B)")
    except FileNotFoundError:
        rep.err("ISO", EBOOT_ISO_PATH, "EBOOT.BIN missing from source ISO.")
        return False

    try:
        afs_lba, _afs_sz = find_iso_file(iso_path, AFS_ISO_PATH)
        with open(iso_path, "rb") as f:
            entries = read_afs_toc(f, afs_lba * SECTOR_SIZE)
        if len(entries) != EXPECTED_AFS_COUNT:
            rep.warn("ISO", AFS_ISO_PATH, f"AFS entry count is {len(entries)} (expected {EXPECTED_AFS_COUNT}).")
        else:
            rep.info("ISO", AFS_ISO_PATH, f"AFS OK ({len(entries)} entries)")
    except Exception as exc:
        rep.err("ISO", AFS_ISO_PATH, f"Failed reading DivaDataList.afs: {exc}")
        return False
    return True


def check_eboot(eboot_path: Path, rep: Report) -> Optional[bytes]:
    if not eboot_path.is_file():
        rep.err("EBOOT", str(eboot_path), "Decrypted EBOOT file not found.", "Dump decrypted EBOOT.BIN with PPSSPP Developer Tools.")
        return None
    data = eboot_path.read_bytes()
    if is_encrypted_eboot(data):
        rep.err("EBOOT", eboot_path.name, "File is still encrypted (~PSP header).", "Enable Developer Tools -> Dump decrypted EBOOT in PPSSPP and boot the game once.")
        return None
    if data[:4] != b"\x7fELF":
        rep.err("EBOOT", eboot_path.name, f"Unexpected magic {data[:4]!r} (expected b'\\x7fELF').", "Provide the decrypted ELF executable.")
        return None
    if len(data) != EXPECTED_EBOOT_SIZE:
        rep.warn("EBOOT", eboot_path.name, f"Size is {len(data):,} B (expected {EXPECTED_EBOOT_SIZE:,} B for ULJM05472 v1.01).")
    else:
        rep.info("EBOOT", eboot_path.name, f"Valid decrypted ELF ({len(data):,} B)")
    return data


def check_texts_and_lyrics(
    eboot_path: Path,
    eboot_bytes: bytes,
    strings_json: Optional[Path],
    lyrics_json: Optional[Path],
    charmap_path: Optional[Path],
    extra_path: Optional[Path],
    rep: Report,
) -> Optional[bytes]:
    charmap = {}
    if charmap_path:
        if not charmap_path.is_file():
            rep.err("CHARMAP", str(charmap_path), "Charmap JSON not found.")
        else:
            try:
                charmap = load_charmap(charmap_path)
                rep.info("CHARMAP", charmap_path.name, f"Loaded {len(charmap)} custom glyph mappings")
            except Exception as exc:
                rep.err("CHARMAP", charmap_path.name, f"Invalid charmap JSON: {exc}", "Use format {\"mappings\": {\"ñ\": \"A1\"}}.")

    code_refs = collect_code_ref_offsets(eboot_bytes)

    # Validate strings JSON schema & source consistency against EBOOT_DEC.BIN
    if strings_json:
        if not strings_json.is_file():
            rep.err("STRINGS", str(strings_json), "Strings JSON not found.")
        else:
            try:
                meta = json.loads(strings_json.read_text(encoding="utf-8"))
                rows = meta.get("strings", [])
                if not isinstance(rows, list):
                    raise ValueError("'strings' must be a list")
                seen_ids = set()
                translated = 0
                jp_mismatch = 0
                bad_ctrl = 0
                for row in rows:
                    sid = str(row.get("id", "<missing>"))
                    if sid in seen_ids:
                        rep.err("STRINGS", sid, "Duplicate string ID in JSON.", "Remove or rename duplicate entry.")
                    seen_ids.add(sid)
                    try:
                        off = int(str(row["offset"]), 16)
                    except Exception:
                        rep.err("STRINGS", sid, f"Invalid offset: {row.get('offset')!r}")
                        continue
                    if not (0 <= off < DATA_END):
                        rep.err("STRINGS", sid, f"Offset 0x{off:X} out of EBOOT .data bounds.")
                        continue
                    # Compare expected JP bytes vs actual decrypted EBOOT bytes
                    jp = str(row.get("jp", ""))
                    if jp:
                        nul = eboot_bytes.find(b"\x00", off, min(len(eboot_bytes), off + 512))
                        if nul != -1:
                            actual_jp = eboot_bytes[off:nul].decode("cp932", errors="replace")
                            if actual_jp != jp:
                                jp_mismatch += 1
                                if jp_mismatch <= 10:
                                    rep.warn(
                                        "STRINGS",
                                        f"{sid} @0x{off:X}",
                                        f"JSON 'jp' differs from EBOOT: json={jp!r} vs eboot={actual_jp!r}",
                                        "Make sure you extracted this JSON from the same EBOOT version.",
                                    )
                    tr = str(row.get("tr") or row.get("es") or "")
                    if tr:
                        translated += 1
                        if any(ord(c) < 0x20 and c not in "\n\r\t" for c in tr):
                            bad_ctrl += 1
                            rep.err("STRINGS", f"{sid} @0x{off:X}", f"Control character (<0x20) in translation: {tr!r}", "Remove stray control bytes.")
                        # Extra check: warn if user modified a code-ref-clamped string beyond its true limit
                        if row.get("clamped_by_code_ref"):
                            try:
                                enc_len = len(encode_text(tr, charmap))
                                max_b = int(row["max_bytes_inplace"])
                                if enc_len > max_b:
                                    rep.err(
                                        "STRINGS",
                                        f"{sid} @0x{off:X}",
                                        f"Clamped PMF/data-adjacent string overflows ({enc_len} > TRUE_MAX {max_b} B): {tr!r}",
                                        "Shorten this string or the game WILL crash (like DIVA Room Triangle).",
                                    )
                            except UnicodeEncodeError:
                                pass
                if jp_mismatch > 10:
                    rep.warn("STRINGS", strings_json.name, f"...and {jp_mismatch - 10} more JP mismatches.")
                if rows and jp_mismatch > max(20, len(rows) // 4):
                    rep.warn(
                        "STRINGS",
                        eboot_path.name,
                        f"High JP mismatch rate ({jp_mismatch}/{len(rows)}). This looks like an ALREADY-TRANSLATED EBOOT!",
                        "Pass the original decrypted Japanese EBOOT_DEC.BIN (not EBOOT_ES.BIN / patched output).",
                    )
                rep.stats["strings_total"] = len(rows)
                rep.stats["strings_translated"] = translated
                rep.info("STRINGS", strings_json.name, f"{translated:,} / {len(rows):,} entries translated (JP mismatches: {jp_mismatch}, bad ctrl: {bad_ctrl})")
            except Exception as exc:
                rep.err("STRINGS", strings_json.name, f"Invalid strings JSON: {exc}")

    # Validate lyrics JSON schema & source consistency
    if lyrics_json:
        if not lyrics_json.is_file():
            rep.err("LYRICS", str(lyrics_json), "Lyrics JSON not found.")
        else:
            try:
                ldata = json.loads(lyrics_json.read_text(encoding="utf-8"))
                songs = ldata.get("songs", [])
                total_lines = 0
                translated_lines = 0
                jp_mismatch = 0
                for song in songs:
                    for ln in song.get("lines", []):
                        total_lines += 1
                        lid = str(ln.get("id", "<missing>"))
                        try:
                            off = int(str(ln["offset"]), 16)
                        except Exception:
                            rep.err("LYRICS", lid, f"Invalid offset: {ln.get('offset')!r}")
                            continue
                        if not (LYRICS_START <= off < 0x32BDDF):
                            rep.err("LYRICS", f"{lid} @0x{off:X}", "Offset outside lyric block range (0x3238CC..0x32BDDF).")
                            continue
                        jp = str(ln.get("jp", ""))
                        nul = eboot_bytes.find(b"\x00", off, off + LYRIC_STRIDE)
                        if nul != -1 and jp:
                            actual_jp = eboot_bytes[off:nul].decode("cp932", errors="replace")
                            if actual_jp != jp:
                                jp_mismatch += 1
                                if jp_mismatch <= 5:
                                    rep.warn("LYRICS", f"{lid} @0x{off:X}", f"JSON 'jp' differs from EBOOT: json={jp!r} vs eboot={actual_jp!r}")
                        tr = str(ln.get("tr") or ln.get("es") or "")
                        if tr:
                            translated_lines += 1
                            if any(ord(c) < 0x20 for c in tr):
                                rep.err("LYRICS", f"{lid} @0x{off:X}", f"Control character in lyric line: {tr!r}")
                if jp_mismatch > 5:
                    rep.warn("LYRICS", lyrics_json.name, f"...and {jp_mismatch - 5} more JP mismatches.")
                rep.stats["lyrics_total"] = total_lines
                rep.stats["lyrics_translated"] = translated_lines
                rep.info("LYRICS", lyrics_json.name, f"{translated_lines:,} / {total_lines:,} lines translated across {len(songs)} songs (JP mismatches: {jp_mismatch})")
            except Exception as exc:
                rep.err("LYRICS", lyrics_json.name, f"Invalid lyrics JSON: {exc}")

    # Validate extra config JSON
    if extra_path:
        if not extra_path.is_file():
            rep.err("EXTRA", str(extra_path), "Extra config JSON not found.")
        else:
            try:
                cfg = json.loads(extra_path.read_text(encoding="utf-8"))
                enabled_fixed = 0
                for row in cfg.get("fixed_patches", []):
                    if not row.get("enabled", True):
                        continue
                    enabled_fixed += 1
                    pid = row.get("id", "<unnamed>")
                    off = int(row["offset"], 16)
                    exp = bytes.fromhex(row["expected_hex"])
                    if bytes(eboot_bytes[off : off + len(exp)]) != exp:
                        rep.err("EXTRA", f"{pid} @0x{off:X}", "expected_hex does not match decrypted EBOOT bytes.", "Verify offset and EBOOT version (ULJM05472 v1.01).")
                    repl_str = row.get("replacement", "")
                    repl = bytes.fromhex(row["replacement_hex"]) if "replacement_hex" in row else encode_text(repl_str, charmap)
                    if len(repl) > len(exp) - 1:
                        rep.err("EXTRA", f"{pid} @0x{off:X}", f"Replacement too long ({len(repl)} > {len(exp)-1} B): {repl_str!r}", "Shorten replacement string.")
                anim = cfg.get("loading_animation")
                if anim and anim.get("enabled", False):
                    xs = anim.get("x_positions", [])
                    idxs = anim.get("sprite_indices", [])
                    if len(xs) != 10 or len(idxs) != 10:
                        rep.err("EXTRA", "loading_animation", "Requires exactly 10 x_positions and 10 sprite_indices.")
                    elif any(not (0 <= int(i) <= 7) for i in idxs):
                        rep.err("EXTRA", "loading_animation", f"sprite_indices must be in 0..7, got {idxs}")
                    else:
                        rep.info("EXTRA", "loading_animation", f"Valid 10-slot loading animation ({idxs})")
                rep.info("EXTRA", extra_path.name, f"Checked {enabled_fixed} enabled fixed patches")
            except Exception as exc:
                rep.err("EXTRA", extra_path.name, f"Invalid extra config: {exc}")

    # Run full patch dry-run (checks overflows, PMF collisions, encoding, tokens, overlaps, .text intact)
    if strings_json or lyrics_json or extra_path:
        try:
            res = patch_eboot(eboot_path, strings_json, lyrics_json, charmap_path, extra_path)
            for msg in res.overflows:
                rep.err("PATCH_QA", "BYTE_OVERFLOW", msg, "Shorten the translated string to fit within its slot.")
            for msg in res.ref_collisions:
                rep.err("PATCH_QA", "PMF_COLLISION", msg, "Shorten the string below TRUE_MAX to avoid crashing the game.")
            for msg in res.bad_encodings:
                rep.err("PATCH_QA", "ENCODING", msg, "Remove unsupported characters or map them in charmap JSON + font PNGs.")
            for ov in res.overlaps:
                rep.err("PATCH_QA", "SLOT_OVERLAP", f"{ov[0]} [{ov[1]}..{ov[2]}) overlaps {ov[3]} [{ov[4]}..{ov[5]})")
            for msg in res.token_mismatches:
                rep.warn("PATCH_QA", "FORMAT_TOKEN", msg, "Keep exact %d / %s / \\n tokens and order from the Japanese source.")
            rep.stats["patched_ui"] = res.ui_applied
            rep.stats["patched_lyrics"] = res.lyrics_applied
            rep.stats["patched_extra"] = res.extra_applied
            if res.ok:
                rep.info("PATCH_QA", "EBOOT", f"Dry-run OK ({res.ui_applied:,} UI + {res.lyrics_applied:,} lyrics + {res.extra_applied} extra, .text untouched)")
            return res.eboot_bytes
        except Exception as exc:
            rep.err("PATCH_QA", "EBOOT", f"Patch dry-run crashed: {exc}")
    return None


def check_textures(
    iso_path: Path,
    textures_dir: Optional[Path],
    xmb_dir: Optional[Path],
    rep: Report,
) -> Tuple[List[Tuple[int, Path]], List[Tuple[str, Path]]]:
    afs_checked: List[Tuple[int, Path]] = []
    xmb_checked: List[Tuple[str, Path]] = []

    if textures_dir:
        if not textures_dir.is_dir():
            rep.err("TEXTURES", str(textures_dir), "Textures directory does not exist.")
        else:
            afs_lba, _ = find_iso_file(iso_path, AFS_ISO_PATH)
            afs_base = afs_lba * SECTOR_SIZE
            with open(iso_path, "rb") as f:
                entries = read_afs_toc(f, afs_base)
                files = [p for p in sorted(textures_dir.iterdir()) if p.is_file() and p.name.split("_", 1)[0].isdigit()]
                if not files:
                    rep.warn("TEXTURES", textures_dir.name, "No `<afs_index>_*.png` files found to inject.")
                for p in files:
                    idx = int(p.name.split("_", 1)[0])
                    if not (0 <= idx < len(entries)):
                        rep.err("TEXTURES", p.name, f"AFS index #{idx} out of range (0..{len(entries)-1}).")
                        continue
                    e = entries[idx]
                    new_data = p.read_bytes()
                    if len(new_data) > e.size:
                        rep.err(
                            "TEXTURES",
                            f"AFS #{idx} {p.name}",
                            f"Size {len(new_data):,} B exceeds original {e.size:,} B (delta +{len(new_data)-e.size:,} B).",
                            "Repack with `cli.py optimize-png` (or reduce palette / use --4bit for logos) to keep TOC intact.",
                        )
                        continue
                    if new_data[:8] == b"\x89PNG\r\n\x1a\n":
                        f.seek(afs_base + e.offset)
                        orig_data = f.read(e.size)
                        if orig_data[:8] == b"\x89PNG\r\n\x1a\n":
                            try:
                                och = parse_png_chunks(orig_data)
                                nch = parse_png_chunks(new_data)
                                ow, oh, _obd, oct_, *_ = struct.unpack(">IIBBBBB", och[b"IHDR"][0])
                                nw, nh, _nbd, nct_, *_ = struct.unpack(">IIBBBBB", nch[b"IHDR"][0])
                                if (nw, nh) != (ow, oh):
                                    rep.err("TEXTURES", f"AFS #{idx} {p.name}", f"Dimensions {nw}x{nh} != original {ow}x{oh}.", "Resize image to exact original dimensions.")
                                if nct_ != oct_:
                                    rep.warn("TEXTURES", f"AFS #{idx} {p.name}", f"Color type {nct_} != original {oct_} (3=indexed P, 2=RGB, 6=RGBA).", "Convert with `cli.py optimize-png` to match original format.")
                                if b"sBIT" in och and b"sBIT" not in nch:
                                    rep.warn("TEXTURES", f"AFS #{idx} {p.name}", "Original PNG has `sBIT` chunk but new PNG is missing it.", "Repack with `cli.py optimize-png` to preserve `sBIT` (avoids PSP boot crash).")
                                _, orig_tz = png_trns_info(orig_data)
                                is_idx, new_tz = png_trns_info(new_data)
                                if is_idx and orig_tz and not new_tz:
                                    rep.err("TEXTURES", f"AFS #{idx} {p.name}", "Indexed PNG lost `tRNS alpha==0` (causes black boxes in-game!).", "Repack with `cli.py optimize-png` which reserves a transparent index.")
                            except Exception as exc:
                                rep.err("TEXTURES", f"AFS #{idx} {p.name}", f"Corrupt PNG structure: {exc}")
                                continue
                    afs_checked.append((idx, p))
                rep.stats["textures_checked"] = len(files)
                rep.info("TEXTURES", textures_dir.name, f"Inspected {len(files)} AFS texture files")

    if xmb_dir:
        if not xmb_dir.is_dir():
            rep.err("XMB", str(xmb_dir), "XMB directory does not exist.")
        else:
            for name in ("ICON0.PNG", "PIC0.PNG", "PIC1.PNG"):
                xp = xmb_dir / name
                if not xp.is_file():
                    continue
                try:
                    _lba, orig_sz = find_iso_file(iso_path, f"PSP_GAME/{name}")
                    xdata = xp.read_bytes()
                    if len(xdata) > orig_sz:
                        rep.err("XMB", name, f"Size {len(xdata):,} B exceeds original {orig_sz:,} B.", "Compress PNG with optimize=True / lower colors.")
                        continue
                    orig_raw = read_iso_file(iso_path, f"PSP_GAME/{name}")
                    ow, oh, *_ = struct.unpack(">IIBBBBB", parse_png_chunks(orig_raw)[b"IHDR"][0])
                    nw, nh, *_ = struct.unpack(">IIBBBBB", parse_png_chunks(xdata)[b"IHDR"][0])
                    if (nw, nh) != (ow, oh):
                        rep.err("XMB", name, f"Dimensions {nw}x{nh} != original {ow}x{oh}.")
                        continue
                    xmb_checked.append((name, xp))
                    rep.info("XMB", name, f"OK ({len(xdata):,} <= {orig_sz:,} B, {nw}x{nh})")
                except Exception as exc:
                    rep.err("XMB", name, f"XMB verification failed: {exc}")
    return afs_checked, xmb_checked


def check_output_iso(
    orig_iso: Path,
    out_iso: Path,
    expected_eboot: Optional[bytes],
    afs_checked: List[Tuple[int, Path]],
    xmb_checked: List[Tuple[str, Path]],
    rep: Report,
) -> None:
    if not out_iso.is_file():
        rep.err("OUT_ISO", str(out_iso), "Compiled output ISO not found.", "Build it first with `cli.py build` or the GUI.")
        return

    if out_iso.stat().st_size != orig_iso.stat().st_size:
        rep.err("OUT_ISO", out_iso.name, f"ISO size changed ({out_iso.stat().st_size:,} != {orig_iso.stat().st_size:,} B).", "Rebuild cleanly from original ISO.")
        return

    # 1. Verify EBOOT (.text untouched + exact match against dry-run)
    orig_eb = read_iso_file(orig_iso, EBOOT_ISO_PATH)
    out_eb = read_iso_file(out_iso, EBOOT_ISO_PATH)
    if out_eb[:4] != b"\x7fELF":
        rep.warn("OUT_ISO", EBOOT_ISO_PATH, "Output EBOOT is not decrypted ELF (still ~PSP?)", "Verify `build` injected EBOOT_DEC.BIN.")
    elif expected_eboot is not None:
        if out_eb[:TEXT_END] != expected_eboot[:TEXT_END]:
            rep.err("OUT_ISO", EBOOT_ISO_PATH, "Output EBOOT .text section differs from source decrypted EBOOT!", "Rebuild immediately; executable code was altered.")
        elif out_eb != expected_eboot:
            diff_pos = next((i for i in range(len(out_eb)) if out_eb[i] != expected_eboot[i]), -1)
            rep.err("OUT_ISO", f"{EBOOT_ISO_PATH} @0x{diff_pos:X}", "Output ISO EBOOT differs from current JSONs/config.", "Rebuild ISO so latest text/lyric changes are applied.")
        else:
            rep.info("OUT_ISO", EBOOT_ISO_PATH, "Exact byte-for-byte match with patched EBOOT & .text intact")

    # 2. Verify DivaDataList.afs TOC byte-for-byte identical to original ISO
    orig_lba, _ = find_iso_file(orig_iso, AFS_ISO_PATH)
    out_lba, _ = find_iso_file(out_iso, AFS_ISO_PATH)
    if orig_lba != out_lba:
        rep.err("OUT_ISO", AFS_ISO_PATH, f"AFS LBA shifted ({out_lba} != {orig_lba}).")
        return
    with open(orig_iso, "rb") as fo, open(out_iso, "rb") as fn:
        fo.seek(orig_lba * SECTOR_SIZE)
        fn.seek(out_lba * SECTOR_SIZE)
        toc_len = 8 + EXPECTED_AFS_COUNT * 8 + 8
        if fo.read(toc_len) != fn.read(toc_len):
            rep.err("OUT_ISO", AFS_ISO_PATH, "AFS TOC differs from original ISO!", "Keep AFS TOC 100% intact to prevent boot crashes.")
        else:
            rep.info("OUT_ISO", AFS_ISO_PATH, "AFS TOC byte-for-byte identical to original ISO")

        # 3. Verify each AFS PNG SHA-256 directly from output ISO
        entries = read_afs_toc(fn, out_lba * SECTOR_SIZE)
        bad_tex = 0
        for idx, p in afs_checked:
            data = p.read_bytes()
            sha_src = hashlib.sha256(data).hexdigest()
            fn.seek(out_lba * SECTOR_SIZE + entries[idx].offset)
            sha_iso = hashlib.sha256(fn.read(len(data))).hexdigest()
            if sha_src != sha_iso:
                bad_tex += 1
                rep.err("OUT_ISO", f"AFS #{idx} {p.name}", "SHA-256 mismatch inside output ISO vs local file.", "Rebuild ISO so latest texture edit is injected.")
        if afs_checked and bad_tex == 0:
            rep.info("OUT_ISO", "AFS_PNGS", f"All {len(afs_checked)} injected AFS PNGs match SHA-256 in ISO")

    # 4. Verify XMB PNGs
    for name, xp in xmb_checked:
        data = xp.read_bytes()
        sha_src = hashlib.sha256(data).hexdigest()
        lba, _ = find_iso_file(out_iso, f"PSP_GAME/{name}")
        with open(out_iso, "rb") as fn:
            fn.seek(lba * SECTOR_SIZE)
            sha_iso = hashlib.sha256(fn.read(len(data))).hexdigest()
        if sha_src != sha_iso:
            rep.err("OUT_ISO", f"PSP_GAME/{name}", "SHA-256 mismatch inside output ISO vs local file.", "Rebuild ISO.")
        else:
            rep.info("OUT_ISO", f"PSP_GAME/{name}", "SHA-256 match in ISO")


def print_report(rep: Report, verbose: bool = False) -> None:
    print("\n=================================================================")
    print("  DIVA 1 TRANSLATION VERIFIER — ANOMALY REPORT")
    print("=================================================================")
    for f in rep.findings:
        if f.severity == "INFO" and not verbose:
            continue
        tag = f"[{f.severity}]"
        print(f"{tag:7s} [{f.section}] {f.location}: {f.message}")
        if f.fix:
            print(f"          -> Fix: {f.fix}")

    print("-----------------------------------------------------------------")
    if rep.stats:
        parts = [f"{k}={v}" for k, v in rep.stats.items()]
        print("  Stats: " + ", ".join(parts))
    print(f"  Errors: {rep.error_count} | Warnings: {rep.warn_count}")
    if rep.error_count == 0:
        print("  STATUS: OK — No critical anomalies detected!")
    else:
        print("  STATUS: FAILED — Review the [ERROR] items above.")
    print("=================================================================\n")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description="Verify every component of a Project DIVA (PSP) translation and pinpoint anomalies.")
    p.add_argument("--iso", help="Original Japanese ISO (ULJM05472 v1.01)")
    p.add_argument("--eboot", help="Decrypted EBOOT.BIN ELF")
    p.add_argument("--strings", help="Translated eboot_strings.json")
    p.add_argument("--lyrics", help="Translated lyrics.json")
    p.add_argument("--charmap", help="Optional charmap JSON (e.g. charmaps/example_es.json)")
    p.add_argument("--extra", help="Optional extra config JSON (e.g. examples/config.example.json)")
    p.add_argument("--textures", help="Optional folder containing `<afs_idx>_*.png` edited textures")
    p.add_argument("--xmb", help="Optional folder containing ICON0.PNG / PIC0.PNG / PIC1.PNG")
    p.add_argument("--out-iso", help="Optional compiled output ISO to byte-verify")
    p.add_argument("--verbose", action="store_true", help="Also print [INFO] checks")
    p.add_argument("--json-report", help="Optional path to save machine-readable report JSON")
    args = p.parse_args()

    rep = Report()
    check_environment(rep)

    iso_ok = False
    iso_path = Path(args.iso) if args.iso else None
    if iso_path:
        iso_ok = check_source_iso(iso_path, rep)

    eboot_bytes = None
    eboot_path = Path(args.eboot) if args.eboot else None
    if eboot_path:
        eboot_bytes = check_eboot(eboot_path, rep)

    expected_eboot = None
    if eboot_path and eboot_bytes is not None:
        expected_eboot = check_texts_and_lyrics(
            eboot_path,
            eboot_bytes,
            Path(args.strings) if args.strings else None,
            Path(args.lyrics) if args.lyrics else None,
            Path(args.charmap) if args.charmap else None,
            Path(args.extra) if args.extra else None,
            rep,
        )

    afs_checked: List[Tuple[int, Path]] = []
    xmb_checked: List[Tuple[str, Path]] = []
    if iso_ok and iso_path and (args.textures or args.xmb):
        afs_checked, xmb_checked = check_textures(
            iso_path,
            Path(args.textures) if args.textures else None,
            Path(args.xmb) if args.xmb else None,
            rep,
        )

    if iso_ok and iso_path and args.out_iso:
        check_output_iso(iso_path, Path(args.out_iso), expected_eboot, afs_checked, xmb_checked, rep)

    print_report(rep, verbose=args.verbose)

    if args.json_report:
        out_r = Path(args.json_report)
        out_r.parent.mkdir(parents=True, exist_ok=True)
        out_r.write_text(
            json.dumps(
                {
                    "ok": rep.error_count == 0,
                    "errors": rep.error_count,
                    "warnings": rep.warn_count,
                    "stats": rep.stats,
                    "findings": [f.__dict__ for f in rep.findings],
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        print(f"[OK] JSON report saved -> {out_r}")

    return 0 if rep.error_count == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
