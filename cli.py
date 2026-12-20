#!/usr/bin/env python3
"""
DIVA 1 (PSP, ULJM05472 v1.01) Open Translation Toolkit CLI.

Commands:
  extract        Extract PNGs, *_log.txt atlases, font tables, Staffroll.bin, and XMB art from a legal ISO.
  extract-texts  Extract Japanese CP932 strings from a decrypted EBOOT.BIN into editable JSON (TRUE_MAX clamped).
  extract-lyrics Extract all 31 song lyric blocks (830 fixed 41-byte slots) from a decrypted EBOOT.BIN.
  patch-fonts-es Reference helper injecting ñ (0xA1) and Ñ (0xA2) into font01.png and font12dot_01.png.
  optimize-png   Convert any edited PNG (or full-color logo with --4bit) into a PSP-safe indexed PNG <= orig size.
  qa             Run QA Pass 1 checks (byte limits, PMF collisions, encoding, format tokens, overlaps).
  build          Compile a translated ISO from original ISO + decrypted EBOOT + JSONs + textures + QA 3/3.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import struct
import sys
from pathlib import Path
from typing import Dict, List

from PIL import Image

from diva1kit.afs import extract_afs_from_iso, read_afs_toc
from diva1kit.eboot import (
    extract_lyrics_json,
    extract_strings_json,
    is_encrypted_eboot,
    patch_eboot,
)
from diva1kit.fonts import patch_spanish_enie
from diva1kit.iso9660 import SECTOR_SIZE, find_iso_file, read_iso_file
from diva1kit.png_psp import (
    make_editable_template,
    png_trns_info,
    save_4bit_curated_logo_png,
    save_psp_indexed_png,
)

AFS_ISO_PATH = "PSP_GAME/USRDIR/media/afs/DivaDataList.afs"
EBOOT_ISO_PATH = "PSP_GAME/SYSDIR/EBOOT.BIN"


def cmd_extract(args: argparse.Namespace) -> int:
    iso = Path(args.iso)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    # 1. Check EBOOT.BIN encryption status
    eboot = read_iso_file(iso, EBOOT_ISO_PATH)
    eboot_out = out / "iso"
    eboot_out.mkdir(parents=True, exist_ok=True)
    if is_encrypted_eboot(eboot):
        print("[!] PSP_GAME/SYSDIR/EBOOT.BIN is encrypted (~PSP).")
        print("    Dump your decrypted ELF using PPSSPP:")
        print("    Settings -> Tools -> Developer Tools -> Dump decrypted EBOOT.BIN on game boot")
        print("    (or run `pspdecrypt` on your own copy) and pass it via --eboot.")
    else:
        dst = eboot_out / "EBOOT_DEC.BIN"
        dst.write_bytes(eboot)
        print(f"[OK] Saved decrypted EBOOT: {dst} ({len(eboot):,} B)")

    # 2. Extract XMB images
    xmb_dir = out / "xmb"
    xmb_dir.mkdir(parents=True, exist_ok=True)
    for name in ("ICON0.PNG", "PIC0.PNG", "PIC1.PNG"):
        try:
            data = read_iso_file(iso, f"PSP_GAME/{name}")
            (xmb_dir / name).write_bytes(data)
            print(f"[OK] XMB {name}: {len(data):,} B")
        except FileNotFoundError:
            pass

    # 3. Extract PNGs, *_log.txt / .txt, font tables, and .bin text tables from DivaDataList.afs
    exts = None if args.all else (".png", ".txt", ".bin")
    afs_dir = out / "afs"
    entries = extract_afs_from_iso(iso, AFS_ISO_PATH, afs_dir, exts=exts)
    print(f"[OK] Extracted {len(entries)} files from {AFS_ISO_PATH} -> {afs_dir}")
    return 0


def cmd_extract_texts(args: argparse.Namespace) -> int:
    out_json = Path(args.out)
    if out_json.is_dir() or out_json.suffix.lower() != ".json":
        out_json = out_json / "eboot_strings.json"
    res = extract_strings_json(Path(args.eboot), out_json)
    clamped = sum(1 for s in res["strings"] if s["clamped_by_code_ref"])
    print(f"[OK] Extracted {res['total_strings']:,} JP strings ({clamped} clamped for PMF/data safety) -> {out_json}")
    return 0


def cmd_extract_lyrics(args: argparse.Namespace) -> int:
    out_json = Path(args.out)
    if out_json.is_dir() or out_json.suffix.lower() != ".json":
        out_json = out_json / "lyrics.json"
    res = extract_lyrics_json(Path(args.eboot), out_json)
    print(f"[OK] Extracted {res['total_songs']} songs ({res['total_lines']} fixed 41-byte lines) -> {out_json}")
    return 0


def cmd_patch_fonts_es(args: argparse.Namespace) -> int:
    patch_spanish_enie(Path(args.afs_dir), Path(args.out))
    return 0


def cmd_make_template(args: argparse.Namespace) -> int:
    res = make_editable_template(
        Path(args.orig),
        Path(args.out),
        blank=args.blank,
        with_guide=not args.no_guide,
    )
    tp = res["template"]
    mode_lbl = "RGBA with transparency" if res["uses_transparency"] else "RGB/RGBA opaque"
    print(f"[OK] Editable template created: {tp}")
    print(f"     Size: {res['width']}x{res['height']} | Mode: {mode_lbl} | Max final bytes: {res['orig_size']:,} B")
    if res["guide"]:
        print(f"[OK] Sprite atlas guide ({res['sprites']} boxes): {res['guide']}")
    print("     Tip: Open the template in Photoshop/GIMP/Krita (color mode is unlocked RGBA),")
    print("          export as PNG with the same dimensions, then run `optimize-png`.")
    return 0


def cmd_optimize_png(args: argparse.Namespace) -> int:
    src = Path(args.input)
    orig = Path(args.orig)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    im = Image.open(src)
    orig_sz = orig.stat().st_size

    if args.four_bit:
        anchors = []
        if args.anchor:
            for hx in args.anchor:
                hx = hx.lstrip("#")
                anchors.append((int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)))
        raw = save_4bit_curated_logo_png(
            im,
            out,
            art_split_x=args.art_split_x,
            white_thr=args.white_thr,
            text_lum_thr=args.text_lum_thr,
            anchor_colors=anchors,
        )
        new_sz = len(raw)
    else:
        _, new_sz = save_psp_indexed_png(orig, im, out, max_colors=args.colors)

    status = "OK" if new_sz <= orig_sz else "EXCEEDS ORIG SIZE"
    print(f"[{status}] {out.name}: {new_sz:,} B vs orig {orig_sz:,} B")

    # Helpful beginner diagnostics
    try:
        import numpy as np
        orig_a = np.array(Image.open(orig).convert("RGBA"))[:, :, 3]
        in_a = np.array(im.convert("RGBA"))[:, :, 3]
        orig_tp = int((orig_a == 0).sum())
        in_tp = int((in_a == 0).sum())
        if orig_tp > 100 and in_tp == 0:
            print(
                f"[!] TIP: Original PNG has {orig_tp:,} transparent pixels (alpha=0), "
                f"but your input is 100% opaque ({im.mode}). Export from Photoshop/GIMP as "
                f"PNG with transparency (RGBA) to match the original and save space!"
            )
    except Exception:
        pass
    if not out.name.split("_", 1)[0].isdigit():
        print(
            f"[!] TIP: Keep the original AFS prefix name (e.g. `{orig.name}`) in `work/textures/` "
            f"so `cli.py build` and `verify_all.py` know which file to replace!"
        )
    if new_sz > orig_sz:
        print(
            "[!] TIP: Reduce colors (`--colors 64` or `--colors 48`), keep unused areas transparent, "
            "remove gradients/noise, or use `--4bit` for opaque logos. See `docs/IMAGE_EDITING_GUIDE.md`."
        )
    return 0 if new_sz <= orig_sz else 1


def _print_qa(res) -> None:
    print("=== QA PASS 1 (TECHNICAL INTEGRITY) ===")
    print(f"  UI strings applied:           {res.ui_applied:,}")
    print(f"  Lyric lines applied:          {res.lyrics_applied:,}")
    print(f"  Extra fixed/anim patches:     {res.extra_applied:,}")
    print(f"  Byte overflows:               {len(res.overflows)}")
    for m in res.overflows:
        print("    [OVERFLOW]", m)
    print(f"  PMF/data reference collisions:{len(res.ref_collisions)}")
    for m in res.ref_collisions:
        print("    [PMF/DATA]", m)
    print(f"  Encoding errors:              {len(res.bad_encodings)}")
    for m in res.bad_encodings:
        print("    [ENC]", m)
    print(f"  Slot overlaps:                {len(res.overlaps)}")
    for m in res.overlaps[:15]:
        print("    [OVERLAP]", m)
    print(f"  Format token warnings:        {len(res.token_mismatches)}")
    for m in res.token_mismatches[:20]:
        print("    [TOKEN]", m)


def cmd_qa(args: argparse.Namespace) -> int:
    res = patch_eboot(
        Path(args.eboot),
        strings_json=Path(args.strings) if args.strings else None,
        lyrics_json=Path(args.lyrics) if args.lyrics else None,
        charmap_path=Path(args.charmap) if args.charmap else None,
        extra_config_path=Path(args.extra) if args.extra else None,
    )
    _print_qa(res)
    return 0 if res.ok else 1


def cmd_build(args: argparse.Namespace) -> int:
    res = patch_eboot(
        Path(args.eboot),
        strings_json=Path(args.strings) if args.strings else None,
        lyrics_json=Path(args.lyrics) if args.lyrics else None,
        charmap_path=Path(args.charmap) if args.charmap else None,
        extra_config_path=Path(args.extra) if args.extra else None,
    )
    _print_qa(res)
    if not res.ok:
        print("\n[!] QA Pass 1 failed — fix errors before building ISO.")
        return 1

    orig_iso = Path(args.iso)
    out_iso = Path(args.out)
    out_iso.parent.mkdir(parents=True, exist_ok=True)
    print(f"\n[*] Copying original ISO -> {out_iso} ...")
    shutil.copyfile(orig_iso, out_iso)

    eboot_lba, eboot_sz = find_iso_file(out_iso, EBOOT_ISO_PATH)
    if eboot_sz != len(res.eboot_bytes):
        raise ValueError(f"EBOOT size mismatch: ISO expects {eboot_sz:,} B, got {len(res.eboot_bytes):,} B")
    eboot_sha = hashlib.sha256(res.eboot_bytes).hexdigest()

    afs_lba, _ = find_iso_file(out_iso, AFS_ISO_PATH)
    afs_base = afs_lba * SECTOR_SIZE

    tex_patches: Dict[int, Path] = {}
    if args.textures:
        tdir = Path(args.textures)
        for p in sorted(tdir.iterdir()):
            if p.is_file() and p.name.split("_", 1)[0].isdigit():
                tex_patches[int(p.name.split("_", 1)[0])] = p

    applied_afs: List[tuple[int, int, str, str]] = []
    applied_xmb: List[tuple[str, int, int, str]] = []

    with open(out_iso, "r+b") as f:
        # 1. Inject EBOOT.BIN
        f.seek(eboot_lba * SECTOR_SIZE)
        f.write(res.eboot_bytes)
        print(f"    [+] {EBOOT_ISO_PATH} @LBA {eboot_lba} ({eboot_sz:,} B) OK")

        # 2. Inject AFS textures (TOC 100% intact)
        entries = read_afs_toc(f, afs_base)
        for idx, ppath in sorted(tex_patches.items()):
            entry = entries[idx]
            new_data = ppath.read_bytes()
            if len(new_data) > entry.size:
                raise ValueError(
                    f"{ppath.name} ({len(new_data):,} B) exceeds original AFS size ({entry.size:,} B). "
                    f"Keep TOC intact by reducing palette size or optimizing with `cli.py optimize-png`."
                )
            if new_data[:8] == b"\x89PNG\r\n\x1a\n":
                f.seek(afs_base + entry.offset)
                _, orig_has_tz = png_trns_info(f.read(entry.size))
                is_idx, new_has_tz = png_trns_info(new_data)
                if is_idx and orig_has_tz and not new_has_tz:
                    raise ValueError(f"{ppath.name} is indexed (P) and lost tRNS alpha==0 compared to original!")
            f.seek(afs_base + entry.offset)
            f.write(new_data)
            if len(new_data) < entry.size:
                f.write(b"\x00" * (entry.size - len(new_data)))
            applied_afs.append((idx, len(new_data), ppath.name, hashlib.sha256(new_data).hexdigest()))
            print(f"    [+] AFS #{idx:4d} {ppath.name}: {entry.size:,} -> {len(new_data):,} B OK")

        # 3. Inject XMB images (optional)
        if args.xmb:
            xdir = Path(args.xmb)
            for xname in ("ICON0.PNG", "PIC0.PNG", "PIC1.PNG"):
                xpath = xdir / xname
                if not xpath.is_file():
                    continue
                xlba, xorig_sz = find_iso_file(out_iso, f"PSP_GAME/{xname}")
                xdata = xpath.read_bytes()
                if len(xdata) > xorig_sz:
                    raise ValueError(f"XMB {xname} ({len(xdata):,} B) exceeds original ({xorig_sz:,} B)")
                f.seek(xlba * SECTOR_SIZE)
                f.write(xdata)
                if len(xdata) < xorig_sz:
                    f.write(b"\x00" * (xorig_sz - len(xdata)))
                applied_xmb.append((xname, xlba, len(xdata), hashlib.sha256(xdata).hexdigest()))
                print(f"    [+] PSP_GAME/{xname} @LBA {xlba}: {xorig_sz:,} -> {len(xdata):,} B OK")

    # QA Pass 2: SHA-256 read-back verification directly from compiled ISO
    with open(out_iso, "rb") as f:
        f.seek(eboot_lba * SECTOR_SIZE)
        assert hashlib.sha256(f.read(eboot_sz)).hexdigest() == eboot_sha, "EBOOT read-back SHA-256 mismatch!"
        entries = read_afs_toc(f, afs_base)
        for idx, sz, nm, sha in applied_afs:
            f.seek(afs_base + entries[idx].offset)
            assert hashlib.sha256(f.read(sz)).hexdigest() == sha, f"AFS #{idx} {nm} read-back SHA-256 mismatch!"
        for xname, xlba, xsz, xsha in applied_xmb:
            f.seek(xlba * SECTOR_SIZE)
            assert hashlib.sha256(f.read(xsz)).hexdigest() == xsha, f"XMB {xname} read-back SHA-256 mismatch!"

    print("\n=== QA PASS 2 (READ-BACK INTEGRITY) ===")
    print(f"  EBOOT SHA-256 OK | {len(applied_afs)} AFS PNGs SHA-256 OK | {len(applied_xmb)} XMB PNGs SHA-256 OK")
    print(f"\n[OK] Output ISO ready: {out_iso} ({out_iso.stat().st_size:,} B)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Open translation toolkit for Hatsune Miku: Project DIVA (PSP, ULJM05472 v1.01)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s_ex = sub.add_parser("extract", help="Extract PNGs, *_log.txt atlases, font tables, and XMB art from a legal ISO")
    s_ex.add_argument("--iso", required=True)
    s_ex.add_argument("--out", default="work")
    s_ex.add_argument("--all", action="store_true", help="Extract all 1,757 AFS entries instead of only .png/.txt/.bin")
    s_ex.set_defaults(func=cmd_extract)

    s_tx = sub.add_parser("extract-texts", help="Extract Japanese CP932 strings from decrypted EBOOT.BIN")
    s_tx.add_argument("--eboot", required=True)
    s_tx.add_argument("--out", default="work/texts/eboot_strings.json")
    s_tx.set_defaults(func=cmd_extract_texts)

    s_ly = sub.add_parser("extract-lyrics", help="Extract all 31 song lyric blocks (830 x 41B) from decrypted EBOOT.BIN")
    s_ly.add_argument("--eboot", required=True)
    s_ly.add_argument("--out", default="work/texts/lyrics.json")
    s_ly.set_defaults(func=cmd_extract_lyrics)

    s_fn = sub.add_parser("patch-fonts-es", help="Inject ñ (0xA1) and Ñ (0xA2) into font01.png and font12dot_01.png")
    s_fn.add_argument("--afs-dir", required=True)
    s_fn.add_argument("--out", default="work/textures")
    s_fn.set_defaults(func=cmd_patch_fonts_es)

    s_tp = sub.add_parser("make-template", help="Create an unlocked RGBA PNG canvas (and optional atlas guide) for Photoshop/GIMP")
    s_tp.add_argument("--orig", required=True, help="Original PNG extracted in work/afs/")
    s_tp.add_argument("--out", default="work/templates", help="Output folder")
    s_tp.add_argument("--blank", action="store_true", help="Create an empty transparent/white canvas instead of copying the original texture")
    s_tp.add_argument("--no-guide", action="store_true", help="Skip generating the *_guide.png sprite bounding-box overlay")
    s_tp.set_defaults(func=cmd_make_template)

    s_op = sub.add_parser("optimize-png", help="Repack PNG to PSP-safe indexed format <= original AFS size")
    s_op.add_argument("--input", required=True)
    s_op.add_argument("--orig", required=True)
    s_op.add_argument("--out", required=True)
    s_op.add_argument("--colors", type=int, default=None)
    s_op.add_argument("--4bit", dest="four_bit", action="store_true", help="Use 16-color curated 4-bit logo packer")
    s_op.add_argument("--art-split-x", type=int, default=0, help="For --4bit: snap dark text right of X to crisp B/W")
    s_op.add_argument("--white-thr", type=int, default=235)
    s_op.add_argument("--text-lum-thr", type=int, default=140)
    s_op.add_argument("--anchor", action="append", help="Pin hex RGB color in 4-bit palette (e.g. --anchor FFCD35)")
    s_op.set_defaults(func=cmd_optimize_png)

    s_qa = sub.add_parser("qa", help="Run QA Pass 1 checks without writing an ISO")
    s_qa.add_argument("--eboot", required=True)
    s_qa.add_argument("--strings")
    s_qa.add_argument("--lyrics")
    s_qa.add_argument("--charmap")
    s_qa.add_argument("--extra")
    s_qa.set_defaults(func=cmd_qa)

    s_bu = sub.add_parser("build", help="Compile translated ISO with full QA checks and SHA-256 read-back")
    s_bu.add_argument("--iso", required=True)
    s_bu.add_argument("--eboot", required=True)
    s_bu.add_argument("--strings")
    s_bu.add_argument("--lyrics")
    s_bu.add_argument("--textures")
    s_bu.add_argument("--xmb")
    s_bu.add_argument("--charmap")
    s_bu.add_argument("--extra")
    s_bu.add_argument("--out", required=True)
    s_bu.set_defaults(func=cmd_build)

    return p


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
