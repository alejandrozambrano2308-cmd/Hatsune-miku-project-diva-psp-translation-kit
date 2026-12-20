# `EBOOT.BIN` Text & Offset Map — *Hatsune Miku: Project DIVA* (`ULJM05472` v1.01)

Decrypted ELF mapping:
- **File offset base:** `0x54`
- **Virtual address base:** `0x08804000` (`va = 0x08804000 + (off - 0x54)`)
- **`.text` (read-only code):** `0x000054 – 0x30B190` *(never modify!)*
- **`.data`:** `0x30B190 – 0x38E144`

---

## 1. Main Text Regions in `.data`

| File Offset Range | Content | Notes |
|---|---|---|
| `0x31F000 – 0x3238CC` | Song/difficulty strings, unlock conditions, room items | Contains ASCII difficulty labels (`0x321C90/A0/EAC`) and pause strings (`0x323734/3C/44`). |
| `0x3238CC – 0x32BDDD` | **31 song lyric blocks** | Fixed stride `41` bytes/line (`40 B` max + `\0`). Do not edit via the UI JSON; use `lyrics.json`. |
| `0x32BDDD – 0x336000` | Post-lyrics strings, room items, unlocks, pause strings | Contains second copy of `RETRY`/`RETURN` (`0x32D678/80`). |
| `0x350000 – 0x374000` | Main UI, Edit Mode, Camera presets, Illustrations (`001–196`), Ad Hoc, Gallery, Clock, Credits, Song Titles | Contains both song title tables, `NOW LOADING` animation arrays, and PMF structs! |
| `0x374000 – 0x38E144` | Trailing data | Checked during extraction; mostly non-text. |

---

## 2. Lyric Blocks (`0x3238CC – 0x32BDDD`)
- Referenced from MIPS functions in `0x0886B400 – 0x0886D000`.
- **31 blocks, 830 total lines** — every line is strictly **`40` encoded bytes + `\0` (`41 B` stride)**.
- PV 27 (*Ievan Polkka*) has no lyric table in `EBOOT.BIN`.
- Song #18 (*Song of Life* / `いのちの歌`) has two title entries in the UI tables (standard + Rin/Len version).

---

## 3. Fixed ASCII / Special Strings (Not Caught by JP-Only Regex)

These appear in `examples/config.example.json`:

| Offset | Original Bytes | Meaning / Screen | Max Bytes (excl. `\0`) |
|---|---|---|---:|
| `0x321C90` | `EASY\0\0\0\0` | Difficulty label | 7 |
| `0x321CA0` | `HARD\0\0\0\0` | Difficulty label | 7 |
| `0x321EAC` | `HARD / \0` | Difficulty prefix | 7 |
| `0x323734` | `RESUME\0\0` | Pause menu button | 7 |
| `0x32373C` | `RETRY\0\0\0` | Pause / Results button (copy 1) | 7 |
| `0x323744` | `RETURN\0\0` | Pause / Results button (copy 1) | 7 |
| `0x32D678` | `RETRY\0\0\0` | Pause / Results button (copy 2) | 7 |
| `0x32D680` | `RETURN\0\0` | Pause / Results button (copy 2) | 7 |
| `0x356720` | `NOW LOADING\0` | Loading fallback string #1 | 11 |
| `0x36C50C` | `\x81\xA1 ATTENTION \x81\xA1\0` | Attention banner (`■ ATTENTION ■`) | 14 |
| `0x36DCEC` | `NOW LOADING\0` | Loading fallback string #2 | 11 |
| `0x36E4B4` | `Page   %2d / %2d\0` | Gallery page counter *(keep `%2d` tokens!)* | 16 |

---

## 4. `NOW LOADING` Animation Tables
| Offset | VA | Type | Original |
|---|---|---|---|
| `0x36D874` | `0x08B71820` | `10 × float32` | Screen X positions of the 10 bouncing tiles (`0037_loading.png`) |
| `0x36D89C` | `0x08B71848` | `10 × uint32` | Tile indices `[5, 6, 7, 4, 6, 0, 1, 3, 5, 2]` (`NOWLOADING`) |

---

## 5. Critical Warnings & Traps

1. **PMF / `.text`-referenced data structs (`TRUE_MAX`):**
   - Several short Japanese strings sit immediately before C++ PMF structs or `.text`-referenced data.
   - Example: **`D1_1993` @ `0x36D298`** (`"BGM変更"`, `7 B`) sits directly before a PMF struct at `0x36D2A0`. Overwriting byte `0x36D2A0` crashes *DIVA Room* immediately when pressing △.
   - `diva1kit.eboot.extract_strings_json()` and `patch_eboot()` automatically clamp **every** string (17 known adjacent strings) using `collect_code_ref_offsets()`. **Never override `clamped_by_code_ref` entries!**
2. **Format tokens:**
   - Preserve exact order and count of `%d`, `%2d`, `%04d`, `%02d`, `%s`, `\n`, `\a`, `\b`, `\c`, `\C`, etc.
   - Example: DIVA Room clock strings expect `%04d`, `%02d` date/time placeholders.
3. **Shared strings:**
   - Some short UI strings (e.g. generic confirmation suffixes) are referenced by multiple menus — test menus after editing shared phrases.
4. **Byte limits vs. character count:**
   - Standard ASCII characters = 1 byte.
   - Shift-JIS full-width / Japanese characters = 2 bytes.
   - Custom single-byte charmap glyphs (like `ñ`=`0xA1`, `Ñ`=`0xA2`) = **1 byte**.
