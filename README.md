# diva1-psp-translation-kit

Open-source extraction, QA, and reinjection toolkit for translating ***Hatsune Miku: Project DIVA* (`ULJM05472` v1.01, PSP)** into **any language**.

> **Legal notice:** This repository contains **zero game files**, ISOs, executables, fonts, textures, or copyrighted lyrics. You must provide your own legally obtained copy of *Hatsune Miku: Project DIVA* (`ULJM05472` v1.01) and dump your own decrypted `EBOOT.BIN`.

---

## Features
- **Pure-Python ISO9660 & CRI AFS extraction** (`DivaDataList.afs` PNGs, `*_log.txt` atlases, fonts, `jis2ucs`/`ucs2jis`, `Staffroll.bin`, and XMB `ICON0`/`PIC0`/`PIC1.PNG`).
- **Full `EBOOT.BIN` text & lyric extraction** into clean, editable JSON:
  - ~1,200+ UI / DIVA Room / Edit Mode / Gallery / Unlock / Camera / Song Title / Artist strings.
  - All **31 song lyric blocks** (`830` fixed 41-byte slots; PV 27 *Ievan Polkka* has no lyric block).
- **Automated crash & corruption guards (battle-tested on PPSSPP and real PSP hardware):**
  - **MIPS `.text` / PMF-struct collision guard** (`collect_code_ref_offsets()`): prevents strings from overflowing into C++ pointer-to-member-function structs (the exact root cause of the DIVA Room △ crash).
  - **TOC-intact AFS reinjection**: every replaced PNG stays `<= orig_size` with `0x00` padding after `IEND`.
  - **PSP-safe indexed PNG writer + `tRNS alpha==0` guard**: prevents black boxes caused by Pillow `FASTOCTREE` dropping transparency metadata.
  - **16-color 4-bit curated logo packer** (`optimize-png --4bit`): lets full-color custom credit logos fit inside `<= 9 KB` opaque slots without posterizing into 5–8 washed-out colors.
  - **Custom single-byte glyph support**: configurable JSON charmap + reference `ñ`/`Ñ` (`0xA1`/`0xA2`) bitmap font patcher for `font01.png` (`8×16`) and `font12dot_01.png` (`6×12`).
  - **SHA-256 read-back verification** on `EBOOT.BIN`, every AFS PNG, and every XMB PNG inside the compiled ISO.

---

## Beginner Mode (No Terminal Required)
On Windows, just double-click **`Abrir_Kit.bat`** (or run `python gui.py`). It installs dependencies automatically if missing and opens a clean graphical window with file pickers, step-by-step buttons, built-in `EBOOT_DEC.BIN` dump help, a PNG optimizer dialog, and a one-click **Anomaly Verifier**.

---

## Full Anomaly Verifier (`verify_all.py`)
Run this anytime (or click **"5. Verificar Todo"** in the GUI) to inspect every layer and pinpoint exact files, IDs, offsets, AFS indices, chunks, and fixes:
```bash
python verify_all.py \
  --iso path/to/ProjectDIVA_JP.iso \
  --eboot work/iso/EBOOT_DEC.BIN \
  --strings work/texts/eboot_strings.json \
  --lyrics work/texts/lyrics.json \
  --charmap charmaps/example_es.json \
  --extra work/extra.json \
  --textures work/textures \
  --xmb work/xmb \
  --out-iso out/ProjectDIVA_TRANSLATED.iso \
  --verbose
```

---

## Quickstart (CLI)

### 1. Install dependencies
```bash
pip install -r requirements.txt
```

### 2. Extract assets from your legal ISO
```bash
python cli.py extract --iso path/to/ProjectDIVA_JP.iso --out work
```

### 3. Dump your decrypted `EBOOT.BIN`
`PSP_GAME/SYSDIR/EBOOT.BIN` in the PSN/UMD ISO is encrypted (`~PSP`). Using PPSSPP:
1. Open **Settings → Tools → Developer Tools**.
2. Enable **Dump decrypted EBOOT.BIN on game boot** (or `DumpFileTypes` / `DumpDecryptedEboot`).
3. Boot your legal ISO once and grab the dumped ELF (3,729,344 B) from `memstick/PSP/SYSTEM/DUMP/`.
4. Place it at `work/iso/EBOOT_DEC.BIN`. *(Remember to disable dumping afterwards.)*

### 4. Extract editable JSONs
```bash
python cli.py extract-texts  --eboot work/iso/EBOOT_DEC.BIN --out work/texts/eboot_strings.json
python cli.py extract-lyrics --eboot work/iso/EBOOT_DEC.BIN --out work/texts/lyrics.json
```
Fill in the `"tr"` field for each string/line without exceeding `max_bytes_inplace` (or `40` bytes for lyrics) and without modifying `control_tokens` (`%d`, `%s`, `\n`, etc.).

### 5. (Optional) Custom glyphs & edited UI textures
- **Reference Spanish `ñ`/`Ñ` glyph patch** (`0xA1`/`0xA2`):
  ```bash
  python cli.py patch-fonts-es --afs-dir work/afs --out work/textures
  ```
  Pass `--charmap charmaps/example_es.json` during `qa` and `build`.
  For other languages (Portuguese, French, German, Polish, Turkish, etc.), adapt `diva1kit/fonts.py` to draw glyphs into the **29 unused half-width slots** on row 1 of `font.txt`.
- **Re-encode any edited UI PNG** into PSP-safe indexed format (`<= original size`):
  ```bash
  python cli.py optimize-png --input edited/0046_title.png --orig work/afs/0046_title.png --out work/textures/0046_title.png
  ```
- **Re-encode a full-color custom credit logo** (e.g. `0027_logo_SEGA.png`, 512×512 opaque, `9,114 B` max):
  ```bash
  python cli.py optimize-png --input custom_logo.png --orig work/afs/0027_logo_SEGA.png --out work/textures/0027_logo_SEGA.png --4bit --art-split-x 196 --anchor FFCD35 --anchor AB1922
  ```

### 6. (Optional) Fixed ASCII strings & `NOW LOADING` animation
Copy `examples/config.example.json` to `work/extra.json`, set `"enabled": true` on entries you want to patch (pause menu `RESUME/RETRY/RETURN`, `EASY/HARD`, `Page   %2d / %2d`, `■ ATTENTION ■`, `NOW LOADING` text and its 10-letter bouncing sprite table).

### 7. Validate (QA) and compile ISO
```bash
python cli.py qa    --eboot work/iso/EBOOT_DEC.BIN --strings work/texts/eboot_strings.json --lyrics work/texts/lyrics.json --charmap charmaps/example_es.json --extra work/extra.json
python cli.py build --iso path/to/ProjectDIVA_JP.iso --eboot work/iso/EBOOT_DEC.BIN --strings work/texts/eboot_strings.json --lyrics work/texts/lyrics.json --textures work/textures --xmb work/xmb --charmap charmaps/example_es.json --extra work/extra.json --out out/ProjectDIVA_TRANSLATED.iso
```

---

## Documentation
- **[docs/IMAGE_EDITING_GUIDE.md](docs/IMAGE_EDITING_GUIDE.md)** — How to edit and export PNGs correctly from Photoshop/GIMP (transparency, exact names, `--4bit` logos, fixing `EXCEEDS ORIG SIZE`).
- **[docs/TECHNICAL_NOTES.md](docs/TECHNICAL_NOTES.md)** — Full reverse-engineering notes, container formats, bugs/crashes solved & root causes, PNG quirks, `NOW LOADING` animation tables, and hardware compatibility rules.
- **[docs/TEXT_MAP.md](docs/TEXT_MAP.md)** — `EBOOT.BIN` `.data` layout, 41-byte lyric slots, 17 PMF/data-adjacent `TRUE_MAX` traps, shared pointers, and fixed ASCII offsets.
- **[docs/UI_ATLAS_MAP.md](docs/UI_ATLAS_MAP.md)** — Complete sprite atlas coordinate guide for Title, Menus, `pv_start_*` (`INICIAR`/`VOLVER`/`FACIL`/`NORMAL`/`DIFICIL`), Gameplay (`0991`/`0993`), Results (`1069`/`1071`/`1073`), `PROGRESO` (`0021`), Edit Mode (`1372`/`1374`/`1376`), Loading (`0037`), and Intro/XMB logos.

---

## Resumen en español
Kit abierto para extraer, validar (QA) y reinyectar traducciones propias de ***Hatsune Miku: Project DIVA* (`ULJM05472` v1.01, PSP)** a cualquier idioma sin incluir ningún archivo con derechos de autor. Incluye todas las guardas técnicas descubiertas durante la traducción independiente al español (guarda estática PMF que evita el crasheo de *DIVA Room* △, TOC de AFS intacta, guarda `tRNS alpha==0`, empaquetador 4-bit de 16 colores para logos, mapeo de glifos personalizados como `ñ`/`Ñ` y verificación SHA-256). Consulta `docs/` para todas las anotaciones técnicas.

## License
MIT — see [LICENSE](LICENSE).
