"""EBOOT.BIN (.data) string/lyric extractor, MIPS PMF-collision guard, and safe patcher."""

from __future__ import annotations

import json
import re
import struct
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

# ULJM05472 v1.01 decrypted ELF layout
BASE_OFF = 0x54
BASE_VA = 0x08804000
TEXT_END = 0x30B190
DATA_START = 0x30B190
DATA_END = 0x38E144
LYRICS_START = 0x3238CC
LYRICS_END = 0x32BDDD
LYRIC_STRIDE = 41  # 40 bytes max + '\0'

TEXT_RANGES: List[Tuple[int, int, str]] = [
    (0x31F000, 0x336000, "songs_items_room_lyrics"),
    (0x350000, 0x374000, "edit_ui_adhoc_errors_credits"),
    (0x374000, DATA_END, "trailing_data"),
]

FMT_RE = re.compile(r"(%[0-9.#+\-]*[diuxXfFeEgGsScp%]|\\[a-zA-Z]|[\n])")
CP932_STR_RE = re.compile(
    rb"((?:[\x0a\x0d\x20-\x7e]|[\x81-\x9f\xe0-\xef][\x40-\x7e\x80-\xfc]|[\xa1-\xdf])+)\x00"
)

# Confirmed song titles corresponding to the 31 lyric blocks (PV 27 Ievan Polkka has no lyrics block)
SONG_TITLES_JP: Dict[int, str] = {
    1: "恋は戦争",
    2: "ワールドイズマイン",
    3: "その一秒スローモーション",
    4: "ひねくれ者",
    5: "メルト",
    6: "Far Away",
    7: "ストロボナイツ",
    8: "Star Story",
    9: "Last Night, Good Night",
    10: "Packaged",
    11: "雨のちSweet*Drops",
    12: "マージナル",
    13: "フキゲンワルツ",
    14: "ミラクルペイント",
    15: "Dreaming Leaf -ユメミルコトノハ-",
    16: "恋スルＶＯＣ＠ＬＯＩＤ",
    17: "荒野と森と魔法の歌",
    18: "いのちの歌",
    19: "ハト",
    20: "moon",
    21: "みくみく菌にご注意♪",
    22: "The secret garden",
    23: "Dear cocoa girls",
    24: "天鵞絨アラベスク",
    25: "ラブリスト更新中？",
    26: "桜ノ雨 - standard edit -",
    27: "みくみくにしてあげる♪【してやんよ】",
    28: "金の聖夜霜雪に朽ちて",
    29: "えれくとりっく・えんじぇぅ",
    30: "あなたの歌姫",
    31: "初音ミクの消失",
}


def off2va(off: int) -> int:
    return BASE_VA + (off - BASE_OFF)


def va2off(va: int) -> int:
    return BASE_OFF + (va - BASE_VA)


def is_encrypted_eboot(data: bytes) -> bool:
    return data[:4] == b"~PSP"


def load_charmap(charmap_path: Optional[Path]) -> Dict[str, bytes]:
    """Load optional JSON charmap mapping single characters -> hex byte strings (e.g. {'ñ': 'A1'})."""
    if not charmap_path:
        return {}
    raw = json.loads(charmap_path.read_text(encoding="utf-8"))
    mapping = raw.get("mappings", raw)
    return {ch: bytes.fromhex(hx) for ch, hx in mapping.items()}


def encode_text(text: str, charmap: Optional[Dict[str, bytes]] = None, base_encoding: str = "cp932") -> bytes:
    """Encode translated string using optional single-byte charmap overrides + base encoding."""
    cmap = charmap or {}
    out = bytearray()
    for ch in text:
        if ch in cmap:
            out.extend(cmap[ch])
        else:
            out.extend(ch.encode(base_encoding))
    return bytes(out)


def collect_code_ref_offsets(eboot_orig: bytes) -> Set[int]:
    """
    Scan MIPS `.text` for `lui + lo16` references into `.data`.

    Why this is critical:
      Some Japanese UI strings sit immediately before C++ pointer-to-member-function (PMF)
      structs or static data tables with only 0-7 bytes of null alignment padding.
      For example, `D1_1993` (`0x36D298`, "BGM変更", 7 B) sits 8 bytes before a PMF struct
      at `0x36D2A0` (`{delta=0, voff=-1, fn=0x08ac3cc4}`). Overwriting past `0x36D29F` crashes
      DIVA Room immediately when pressing Triangle!
    """
    refs: Set[int] = set()
    lui: Dict[int, int] = {}
    for off in range(BASE_OFF, TEXT_END, 4):
        w = struct.unpack_from("<I", eboot_orig, off)[0]
        op = w >> 26
        rs = (w >> 21) & 31
        rt = (w >> 16) & 31
        imm = w & 0xFFFF
        simm = imm - 0x10000 if imm & 0x8000 else imm
        if op == 0x0F:  # lui
            lui[rt] = imm << 16
        elif op in (0x09, 0x0D, 0x20, 0x21, 0x23, 0x24, 0x25, 0x28, 0x29, 0x2B, 0x31, 0x39):
            if rs in lui:
                hi = lui[rs]
                if 0x08B00000 <= hi <= 0x08C00000:
                    va = hi + (imm if op == 0x0D else simm)
                    if 0x08B0F000 <= va < 0x08B93000:
                        refs.add(va2off(va))
        elif op == 0 and (w & 63) == 8 and rs == 31:  # jr $ra
            lui.clear()
    return refs


def _build_pointer_index(data: bytes) -> Dict[int, List[int]]:
    va_lo, va_hi = off2va(DATA_START), off2va(DATA_END)
    ptrs: Dict[int, List[int]] = {}
    for off in range(DATA_START, DATA_END - 3, 4):
        val = struct.unpack_from("<I", data, off)[0]
        if va_lo <= val < va_hi:
            ptrs.setdefault(val, []).append(off)
    return ptrs


def _has_jp_char(s: str) -> bool:
    return any(0x3040 <= ord(c) <= 0x30FF or 0x3400 <= ord(c) <= 0x9FFF or 0xFF01 <= ord(c) <= 0xFF60 for c in s)


def _categorize(off: int, s: str, region: str) -> str:
    if region == "songs_items_room_lyrics":
        if 0x3237E0 <= off <= 0x32F000:
            return "lyrics"
        if any(k in s for k in ("ポスター", "ルーム", "ベッド", "机")):
            return "diva_room_item"
        if any(k in s for k in ("GREAT", "HARD", "NORMAL", "EASY", "追加されました", "クリア")):
            return "unlock_condition"
        return "songs_modules_room"
    if region == "edit_ui_adhoc_errors_credits":
        if s.startswith("イラスト") and len(s) <= 10:
            return "illustration_name"
        if "【" in s and any(k in s for k in ("正面", "右", "左", "上", "下", "近", "中", "遠")):
            return "camera_preset"
        if any(k in s for k in ("エディット", "ターゲット", "プリセット", "リズムゲーム", "アングル")):
            return "edit_mode"
        if any(k in s for k in ("ルームが見つかり", "受信", "通信", "アドホック")):
            return "adhoc_network"
        if 0x36E800 <= off <= 0x373000:
            return "credits_or_names"
        return "ui_misc"
    return region


def extract_strings_json(eboot_path: Path, out_json: Path) -> dict:
    """Extract all Japanese CP932 strings from `.data` with safe `max_bytes_inplace` clamped by `.text` refs."""
    data = eboot_path.read_bytes()
    if is_encrypted_eboot(data):
        raise ValueError("EBOOT.BIN is still encrypted (~PSP). Dump decrypted ELF via PPSSPP first.")

    ptr_index = _build_pointer_index(data)
    code_refs = collect_code_ref_offsets(data)

    items: List[Dict[str, object]] = []
    seen_offs: Set[int] = set()
    seq = 1

    for r_start, r_end, r_name in TEXT_RANGES:
        if r_name == "trailing_data":
            continue
        for m in CP932_STR_RE.finditer(data[r_start:r_end]):
            abs_off = r_start + m.start()
            if abs_off in seen_offs:
                continue
            # Lyrics live in fixed 41-byte slots handled by extract_lyrics_json()
            if LYRICS_START <= abs_off <= 0x32BDDF:
                continue
            raw = m.group(1)
            va = off2va(abs_off)
            d_ptrs = ptr_index.get(va, [])
            has_c_ref = abs_off in code_refs
            if abs_off > 0 and data[abs_off - 1] != 0x00 and not d_ptrs and not has_c_ref:
                continue
            try:
                jp = raw.decode("cp932")
            except UnicodeDecodeError:
                continue
            if not jp.strip() or any(ord(c) < 0x20 and c not in "\n\r\t" for c in jp) or not _has_jp_char(jp):
                continue
            # Drop unreferenced 1-char binary float/pointer false-positives (e.g. '砲', '海', '撮')
            if len(jp) == 1 and not d_ptrs and not has_c_ref:
                continue

            pad_end = abs_off + len(raw) + 1
            while pad_end < DATA_END and data[pad_end] == 0x00:
                pad_end += 1
            raw_max_b = max(len(raw), pad_end - abs_off - 1)

            # Clamp max_bytes_inplace against first `.text`-referenced offset after orig null terminator
            safe_end = abs_off + raw_max_b + 1
            for p_off in range(abs_off + len(raw) + 1, safe_end):
                if p_off in code_refs:
                    safe_end = p_off
                    break
            true_max_b = min(raw_max_b, safe_end - abs_off - 1)

            items.append(
                {
                    "id": f"D1_{seq:04d}",
                    "offset": f"0x{abs_off:X}",
                    "va": f"0x{va:X}",
                    "orig_bytes": len(raw),
                    "max_bytes_inplace": true_max_b,
                    "clamped_by_code_ref": true_max_b < raw_max_b,
                    "region": r_name,
                    "category": _categorize(abs_off, jp, r_name),
                    "data_ptrs": [f"0x{p:X}" for p in d_ptrs],
                    "has_code_ref": has_c_ref,
                    "control_tokens": FMT_RE.findall(jp),
                    "jp": jp,
                    "tr": "",
                }
            )
            seen_offs.add(abs_off)
            seq += 1

    cats = Counter(str(x["category"]) for x in items)
    payload = {
        "game": "Hatsune Miku: Project DIVA (ULJM05472 v1.01)",
        "encoding": "cp932",
        "instructions": "Fill in the 'tr' field (or 'es' if migrating legacy files). Never exceed max_bytes_inplace or alter control_tokens.",
        "total_strings": len(items),
        "category_counts": dict(cats.most_common()),
        "strings": items,
    }
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return payload


def extract_lyrics_json(eboot_path: Path, out_json: Path) -> dict:
    """Extract all 31 song lyric blocks (830 fixed 41-byte slots)."""
    data = eboot_path.read_bytes()
    if is_encrypted_eboot(data):
        raise ValueError("EBOOT.BIN is still encrypted (~PSP). Dump decrypted ELF via PPSSPP first.")

    va_lo, va_hi = off2va(LYRICS_START), off2va(0x32BE00)
    refs: List[Tuple[int, int]] = []
    reg_hi: Dict[int, int] = {}
    for pc in range(0x0886B400, 0x0886D000, 4):
        w = struct.unpack_from("<I", data, va2off(pc))[0]
        op = (w >> 26) & 0x3F
        if op == 0x0F:
            reg_hi[(w >> 16) & 0x1F] = (w & 0xFFFF) << 16
        elif op == 0x09:
            rs = (w >> 21) & 0x1F
            imm = w & 0xFFFF
            simm = imm - 0x10000 if imm >= 0x8000 else imm
            if rs in reg_hi:
                va = (reg_hi[rs] + simm) & 0xFFFFFFFF
                if va_lo <= va < va_hi:
                    refs.append((pc, va2off(va)))

    seen: Set[int] = set()
    uniq: List[Tuple[int, int]] = []
    for pc, off in sorted(refs, key=lambda x: x[1]):
        if off not in seen and off < LYRICS_END:
            seen.add(off)
            uniq.append((pc, off))

    songs_out = []
    total_lines = 0
    for idx, (pc, start_off) in enumerate(uniq, start=1):
        limit_off = uniq[idx][1] if idx < len(uniq) else LYRICS_END
        nlines = (limit_off - start_off) // LYRIC_STRIDE
        lines = []
        for li in range(nlines):
            lo = start_off + li * LYRIC_STRIDE
            raw = data[lo : lo + LYRIC_STRIDE]
            nul = raw.find(b"\x00")
            if nul == -1:
                raise ValueError(f"Missing null terminator in song {idx} line {li} @0x{lo:X}")
            lines.append(
                {
                    "id": f"LYR_{idx:02d}_{li+1:02d}",
                    "offset": f"0x{lo:X}",
                    "orig_bytes": nul,
                    "max_bytes": 40,
                    "jp": raw[:nul].decode("cp932", errors="replace"),
                    "tr": "",
                }
            )
        total_lines += len(lines)
        songs_out.append(
            {
                "song_index": idx,
                "title_jp": SONG_TITLES_JP.get(idx, f"Song_{idx:02d}"),
                "code_ref_pc": f"0x{pc:X}",
                "start_offset": f"0x{start_off:X}",
                "slot_stride_bytes": LYRIC_STRIDE,
                "max_bytes_per_line": 40,
                "line_count": len(lines),
                "lines": lines,
            }
        )

    payload = {
        "game": "Hatsune Miku: Project DIVA (ULJM05472 v1.01)",
        "instructions": "Fill in 'tr' (or 'es'). Strict limit: 40 encoded bytes per line (41-byte fixed slot incl. '\\0').",
        "total_songs": len(songs_out),
        "total_lines": total_lines,
        "songs": songs_out,
    }
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return payload


@dataclass
class PatchResult:
    eboot_bytes: bytes
    ui_applied: int
    lyrics_applied: int
    extra_applied: int
    overflows: List[str]
    ref_collisions: List[str]
    bad_encodings: List[str]
    token_mismatches: List[str]
    overlaps: List[Tuple[str, str, str, str, str, str]]

    @property
    def ok(self) -> bool:
        return not (self.overflows or self.ref_collisions or self.bad_encodings or self.overlaps)


def patch_eboot(
    eboot_orig_path: Path,
    strings_json: Optional[Path] = None,
    lyrics_json: Optional[Path] = None,
    charmap_path: Optional[Path] = None,
    extra_config_path: Optional[Path] = None,
) -> PatchResult:
    """Apply translations + QA Pass 1 checks (bytes, PMF collisions, encoding, format tokens, overlaps)."""
    orig = eboot_orig_path.read_bytes()
    if is_encrypted_eboot(orig):
        raise ValueError("EBOOT.BIN is still encrypted (~PSP). Dump decrypted ELF via PPSSPP first.")

    buf = bytearray(orig)
    code_refs = collect_code_ref_offsets(orig)
    charmap = load_charmap(charmap_path)

    overflows: List[str] = []
    ref_collisions: List[str] = []
    bad_encodings: List[str] = []
    token_mismatches: List[str] = []
    touched: List[Tuple[int, int, str]] = []
    ui_applied = 0
    lyrics_applied = 0
    extra_applied = 0

    def _get_tr(item: dict) -> str:
        return str(item.get("tr") or item.get("es") or "")

    # 1. UI strings (skipping lyrics region)
    if strings_json and strings_json.exists():
        meta = json.loads(strings_json.read_text(encoding="utf-8"))
        for item in meta.get("strings", []):
            tr = _get_tr(item)
            if not tr:
                continue
            sid = item["id"]
            off = int(item["offset"], 16)
            if LYRICS_START <= off <= 0x32BDDF:
                continue
            jp = item["jp"]
            orig_b = int(item["orig_bytes"])
            max_b = int(item["max_bytes_inplace"])
            try:
                enc = encode_text(tr, charmap)
            except UnicodeEncodeError as exc:
                bad_encodings.append(f"{sid}: {exc} -> {tr!r}")
                continue

            safe_end = off + max_b + 1
            for p_off in range(off + orig_b + 1, safe_end):
                if p_off in code_refs:
                    safe_end = p_off
                    break
            safe_max_b = min(max_b, safe_end - off - 1)
            if len(enc) > safe_max_b:
                if len(enc) <= max_b:
                    ref_collisions.append(f"{sid} @{item['offset']} ({len(enc)} > TRUE_MAX {safe_max_b}, ref @0x{safe_end:X}): {tr!r}")
                else:
                    overflows.append(f"{sid} @{item['offset']} ({len(enc)} > {max_b}): {tr!r}")
                continue

            jp_toks = FMT_RE.findall(jp)
            tr_toks = FMT_RE.findall(tr)
            if jp_toks != tr_toks:
                token_mismatches.append(f"{sid}: JP={jp_toks} vs TR={tr_toks} ({jp!r} -> {tr!r})")

            buf[off : off + len(enc)] = enc
            buf[off + len(enc) : safe_end] = b"\x00" * (safe_end - (off + len(enc)))
            touched.append((off, safe_end, sid))
            ui_applied += 1

    # 2. Fixed 41-byte lyric slots
    if lyrics_json and lyrics_json.exists():
        ldata = json.loads(lyrics_json.read_text(encoding="utf-8"))
        for song in ldata.get("songs", []):
            for ln in song.get("lines", []):
                tr = _get_tr(ln)
                if not tr:
                    continue
                lid = ln["id"]
                off = int(ln["offset"], 16)
                max_b = int(ln.get("max_bytes", 40))
                try:
                    enc = encode_text(tr, charmap)
                except UnicodeEncodeError as exc:
                    bad_encodings.append(f"{lid}: {exc} -> {tr!r}")
                    continue
                if len(enc) > max_b:
                    overflows.append(f"{lid} @{ln['offset']} ({len(enc)} > {max_b}): {tr!r}")
                    continue
                buf[off : off + len(enc)] = enc
                buf[off + len(enc) : off + LYRIC_STRIDE] = b"\x00" * (LYRIC_STRIDE - len(enc))
                touched.append((off, off + LYRIC_STRIDE, lid))
                lyrics_applied += 1

    # 3. Optional extra patches (fixed ASCII strings, ATTENTION label, NOW LOADING animation table)
    if extra_config_path and extra_config_path.exists():
        cfg = json.loads(extra_config_path.read_text(encoding="utf-8"))
        for row in cfg.get("fixed_patches", []):
            if not row.get("enabled", True):
                continue
            off = int(row["offset"], 16)
            expected = bytes.fromhex(row["expected_hex"])
            repl_str = row.get("replacement", "")
            repl = bytes.fromhex(row["replacement_hex"]) if "replacement_hex" in row else encode_text(repl_str, charmap)
            pid = row.get("id", f"EXTRA_{off:X}")
            if len(repl) > len(expected) - 1:
                overflows.append(f"{pid} @0x{off:X} ({len(repl)} > {len(expected)-1}): {repl_str!r}")
                continue
            if bytes(buf[off : off + len(expected)]) != expected:
                continue
            buf[off : off + len(repl)] = repl
            buf[off + len(repl) : off + len(expected)] = b"\x00" * (len(expected) - len(repl))
            touched.append((off, off + len(expected), pid))
            extra_applied += 1

        anim = cfg.get("loading_animation")
        if anim and anim.get("enabled", False):
            x_off = int(anim.get("x_offset", "0x36D874"), 16)
            i_off = int(anim.get("idx_offset", "0x36D89C"), 16)
            xs = [float(v) for v in anim["x_positions"]]
            idxs = [int(v) for v in anim["sprite_indices"]]
            if len(xs) != 10 or len(idxs) != 10:
                raise ValueError("loading_animation requires exactly 10 x_positions and 10 sprite_indices")
            struct.pack_into("<10f", buf, x_off, *xs)
            struct.pack_into("<10I", buf, i_off, *idxs)
            touched.append((x_off, x_off + 40, "LOADING_ANIM_X"))
            touched.append((i_off, i_off + 40, "LOADING_ANIM_IDX"))
            extra_applied += 1

    # Verify .text untouched & exact ELF size preserved
    assert len(buf) == len(orig), "EBOOT size changed unexpectedly!"
    assert bytes(buf[:TEXT_END]) == orig[:TEXT_END], "FATAL: .text region was modified!"

    touched.sort()
    overlaps: List[Tuple[str, str, str, str, str, str]] = []
    for i in range(len(touched) - 1):
        a0, a1, aid = touched[i]
        b0, b1, bid = touched[i + 1]
        if a1 > b0:
            overlaps.append((aid, hex(a0), hex(a1), bid, hex(b0), hex(b1)))

    return PatchResult(
        eboot_bytes=bytes(buf),
        ui_applied=ui_applied,
        lyrics_applied=lyrics_applied,
        extra_applied=extra_applied,
        overflows=overflows,
        ref_collisions=ref_collisions,
        bad_encodings=bad_encodings,
        token_mismatches=token_mismatches,
        overlaps=overlaps,
    )
