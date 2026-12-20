# Technical Notes & Engineering Findings — *Hatsune Miku: Project DIVA* (`ULJM05472` v1.01)

This document consolidates every verified technical finding, format specification, and crash root cause discovered while building a full independent translation from scratch starting exclusively from the original Japanese ISO.

---

## 1. ISO Structure & Containers

| ISO Path | Size (B) | Format | Role |
|---|---:|---|---|
| `PSP_GAME/SYSDIR/EBOOT.BIN` | 3,729,344 | `~PSP` (encrypted) | Main executable. Must be decrypted from your own legal copy. Contains UI text, song titles, artist credits, lyrics, and animation tables. |
| `PSP_GAME/SYSDIR/BOOT.BIN` | 3,728,996 | Zeroed dummy | Unused on PSN v1.01. |
| `PSP_GAME/PARAM.SFO` | 472 | `\x00PSF` | `DISC_ID=ULJM05472`, `DISC_VERSION=1.01`. |
| `PSP_GAME/USRDIR/media/afs/DivaDataList.afs` | 317,603,840 | CRI AFS (`AFS\x00`) | 1,757 sector-aligned files: fonts, `jis2ucs`/`ucs2jis`, PNG sprites, `*_log.txt` atlases, `.igb` models, `Staffroll.bin`, save icons. |
| `PSP_GAME/USRDIR/media/afs/DivaScriptList.afs` | 2,187,264 | CRI AFS (`AFS\x00`) | 96 `pv_*_{easy,normal,hard}.dsc` chart scripts. |
| `PSP_GAME/USRDIR/media/afs/DivaSoundList.afs` | 952,094,720 | CRI AFS (`AFS\x00`) | Audio streams and voices. |
| `PSP_GAME/ICON0.PNG`, `PIC0.PNG`, `PIC1.PNG` | varies | PNG | XMB icon, overlay banner, and background artwork (replaceable in-place if `<= orig_size`). |

### ISO trailing gaps (diagnostic)
- `DivaDataList.afs` ends at LBA `219048` (`16,384 B` gap before `DivaScriptList.afs` at LBA `219056`).
- `DivaSoundList.afs` ends at LBA `685018` (`12,288 B` gap before end of volume at LBA `685024`).

### CRI AFS Layout (`DivaDataList.afs`)
- `0x00`: `b"AFS\x00"` + `uint32 count` (`1757`).
- `0x08`: `count × (uint32 offset, uint32 size)`.
- Immediately after TOC (`0x36F0`): `(uint32 dir_off, uint32 dir_size)` (`dir_off = 0x12ECF000`, `dir_size = 84,336 B`), pointing to `count` 48-byte records (first 32 bytes = null-terminated ASCII filename).
- Entries are aligned to `2048`-byte sector boundaries.

---

## 2. Validated Reinjection Rules (PPSSPP + Real PSP Hardware)

### Rule A — Keep `DivaDataList.afs` TOC 100% intact
In our earliest prototype (v1), changing AFS TOC sizes alongside PNGs missing `sBIT` caused an immediate boot crash (`PC: 0x088450a8`, while parsing `media/sprite/%d.txt`).
**Fix:** Keep every replaced file strictly `<= orig_size` and zero-pad (`0x00`) trailing bytes after `IEND`. This works reliably on both PPSSPP and real PSP hardware.

### Rule B — Exact PSP/Dingo PNG Chunk Sequence
Re-encode indexed (`color_type = 3`) PNGs following the game's original chunk layout:
```text
IHDR -> sBIT (08 08 08, if original had it) -> PLTE -> tRNS (if original had it) -> IDAT (8 KB chunks, zlib level 6..9) -> IEND
```

### Rule C — `tRNS` Transparency Trap (Black Boxes Bug)
When using Pillow's `rgba.quantize(method=Image.Quantize.FASTOCTREE)`, `q.info["transparency"]` can come back empty! Saving that image directly writes `255` across `tRNS`, turning transparent sprite regions into solid black rectangles in-game (`title.png`, `menu_basic02.png`, `edit_button.png`, etc.).
**Fix implemented in `diva1kit/png_psp.py`:**
1. Extract `PLTE` and `tRNS` directly from Pillow's encoded PNG byte stream.
2. Whenever the original AFS PNG contained an `alpha == 0` entry in `tRNS`, explicitly reserve one palette index with `alpha == 0` and assign all `alpha == 0` pixels to it.
3. Verify `orig_has_tz => new_has_tz` automatically during `cli.py build`. *(Note: opaque logos like `0027_logo_SEGA.png` have no `tRNS` in `ORIG`, so the guard only enforces `alpha == 0` when the original had it.)*

### Rule D — Full-Color Custom Logos in Tiny Slots (`0027_logo_SEGA.png`)
`0027_logo_SEGA.png` (`AFS #27`) is `512×512` opaque indexed (`orig_size = 9,114 B`, `slot_capacity = 10,240 B`, no `tRNS`).
- Naive 8-color `MEDIANCUT` quantization wastes 2–3 slots on near-white noise (`#FFFFFF`, `#FFFCFC`, `#FFFEFC`), crushing artwork into ~5 muted colors.
- **Solution (`diva1kit/png_psp.py:save_4bit_curated_logo_png`):**
  1. Snap near-white background noise (`R,G,B >= 235`) to pure `#FFFFFF`.
  2. Snap dark text region (`x >= art_split_x`) to crisp black/white.
  3. Pack as **4-bit indexed** (`2 px/byte`, half the raw scanline size of 8-bit) using **16 curated colors** (white, black, user-pinned anchor RGBs + saturation-weighted k-means).
  4. Apply 1-pixel despeckle passes on the art interior (removes isolated dithering speckles and slashes DEFLATE size by ~1.5 KB).
  5. Test PNG filters `0..4` and pick the smallest result.
  - Result: vibrant 16-color `512×512` illustration at **`8,647 B <= 9,114 B`**!
- **Display crop discovery (`0026_logo_SEGA_log.txt`):**
  - Entry is `logo_SEGA.png 0 1 512 511`.
  - In-game aspect ratio is **exact 1:1** (`scale_x / scale_y = 1.001`), NOT stretched — the engine displays the centered `~480×272` vertical band of the `512×512` canvas (so keep key artwork/text centered vertically between `y = 120` and `y = 392`).

---

## 3. Text Encoding & Bitmap Font System

| AFS # | File | Size (B) | Format | Notes |
|---:|---|---:|---|---|
| `7` | `jis2ucs.bin` | 131,072 | `65536 × uint16 LE` | JIS kuten → UCS-2 (`7,769` non-zero entries). Already maps 91 Latin-1 chars (`ñ`↔`0x2967`, `Ñ`↔`0x2948`, etc.). |
| `8` | `ucs2jis.bin` | 131,072 | `65536 × uint16 LE` | UCS-2 → JIS kuten (`7,766` non-zero entries). |
| `9` | `font.txt` | 7,168 | `CP932` CRLF | 112-line glyph atlas map (`3,566` glyphs). Lines 0–1 are 64 half-width chars/row; line 1 contains **29 unused half-width slots**! Line 14 has 12 unused full-width slots. |
| `10`–`13` | `font01..04.png` | `512×512` | 4-bit `P + sBIT + tRNS` | Main outlined font (`8×16` half-width cells; idx `6` = transparent, `7` = white fill, `2` = dark outline). |
| `14`–`17` | `font12dot_01..04.png` | `512×512` | 4-bit `P + sBIT + tRNS` | Small UI/tooltip font (`6×12` half-width cells; idx `0` = transparent, `7` = white solid, `5` = soft white). |

### Adding Custom Language Glyphs (e.g., `ñ`/`Ñ`, `ç`, `ã`, `é`, `ü`, etc.)
Because the engine uses raw **CP932** null-terminated strings, single-byte slots `0xA1`–`0xDF` (half-width katakana region) map straight to row 1 of `font.txt`!
- In Spanish, `0xA1` (`｡`, row 1 col 30) and `0xA2` (`｢`, row 1 col 31) had **0 occurrences** across vanilla game text, so we drew `ñ` and `Ñ` directly into those cells in `0010_font01.png` and `0014_font12dot_01.png`, left `font.txt`/`jis2ucs`/`ucs2jis` untouched, and encoded `ñ -> 0xA1`, `Ñ -> 0xA2`.
- **Important:** Do **not** test strings containing custom mapped bytes with Python's `.encode("cp932")` — always use `diva1kit.eboot.encode_text(s, charmap)`.

---

## 4. Major Crashes Solved (Lessons Learned)

### 4.1 Boot Crash (`PC: 0x088450a8`)
- **Cause:** AFS TOC sizes altered + missing PNG `sBIT` chunks.
- **Fix:** Keep AFS TOC untouched (`<= orig_size` + zero-pad) and keep exact `IHDR -> sBIT -> PLTE -> tRNS -> IDAT(8KB) -> IEND` chunk layout.

### 4.2 DIVA Room △ Crash (`PC: 0x00000000`, `RA: 0x08ac3cf4`)
- **Root cause (100% proven):** String `D1_1993` at `0x36D298` (`"BGM変更\0"`, `7 B`) appeared to have `max_bytes_inplace = 11` because of trailing null padding up to `0x36D2A3`. However, `0x36D2A0` was actually the start of a **C++ pointer-to-member-function (PMF) struct** `{delta=0, voff=-1, fn=0x08ac3cc4}`!
- Writing `"Cambiar BGM"` overwrote `delta = 0` with `"BGM\0"` (`0x004D4742`), shifting `$s4` by `+5,064,514` bytes when pressing △ and jumping to `0x00000000`!
- **Permanent fix:** `collect_code_ref_offsets()` scans the entire MIPS `.text` (`0x54..0x30B190`) for `lui + lo16` references into `.data` and automatically clamps every string's `TRUE_MAX` so no translation can ever touch referenced data or PMF structs!

### 4.3 `NOW LOADING` Animated Letter Table
The corner loading animation uses **10 bouncing sprite slots** drawn from `0037_loading.png` (`64×32`, 8 tiles of `16×16` in a 4×2 grid), controlled directly by two `.data` arrays (no `.text` patch required!):
- `0x36D874` (VA `0x08B71820`): **10 `float32` X coordinates** (left-to-right screen positions on `480×272`).
- `0x36D89C` (VA `0x08B71848`): **10 `uint32` sprite indices** (`0..7`). Original = `[5,6,7,4,6,0,1,3,5,2]` (`N O W L O A D I N G`).
- To shorten to an 8-letter word (e.g., Spanish `CARGANDO`), make tile `7` fully transparent and put `7` in the unused trailing slots (`[3,0,4,2,0,5,1,6,7,7]`).
- Two static ASCII fallback strings also exist at `0x356720` and `0x36DCEC` (`"NOW LOADING\0"`).

---

## 5. Other Files Confirmed
- **`AFS #1710 Staffroll.bin` (20,148 B):** Binary table containing null-terminated Shift-JIS strings paired with `uint32` type/duration/color fields.
- **Unscanned `.data` check:** `0x30B190–0x31F000` and `0x336000–0x350000` contain zero remaining Japanese UI strings (only tables/data/code references).
