# Image Editing & PNG Optimization Guide — *Project DIVA* (`ULJM05472` v1.01)

Every texture inside `DivaDataList.afs` must obey **4 strict rules** so the game renders cleanly and never crashes on PPSSPP or real PSP hardware.

---

## The 4 Golden Rules

1. **Exact same dimensions (`W × H`)** as the original file in `work/afs/` (e.g. `512×512`, `512×256`, `480×272`, `64×32`). Never resize or crop.
2. **Exact same AFS filename prefix** when saving into `work/textures/`:
   - CORRECT: `work/textures/0770_SGI01_99_00.png`, `work/textures/0046_title.png`
   - WRONG: `work/textures/Sin título-1.png` *(the builder won't know which AFS entry to replace!)*
   - *(The GUI now auto-fills the exact filename when you pick the original PNG.)*
   - XMB files (`ICON0.PNG`, `PIC0.PNG`, `PIC1.PNG`) go into `work/xmb/` without any numeric prefix.
3. **Preserve transparency (`RGBA`)!**
   - Many `512×512` game images (like `0770_SGI01_99_00.png` or `pv_start_*.png`) leave large areas **completely transparent (`alpha = 0`)**.
   - If you export from Photoshop/GIMP as opaque `RGB` (e.g. white or black background filling the empty canvas), file size **doubles** and sprites render as solid boxes in-game.
   - **Export from Photoshop / GIMP / Krita as PNG with transparency (RGBA, 8-bit/channel).** Metadata (`XMP`, `pHYs`, DPI) is stripped automatically by `optimize-png`.
4. **Final byte size must be `<= original size`** (keeps the `DivaDataList.afs` TOC 100% intact).

---

## Step 0: Create an Unlocked Editable Canvas (`make-template`)
Original PSP PNGs are saved in **Indexed Color (`P`)** mode, which locks layers, text tools, and soft brushes in Photoshop/GIMP. Generate a clean **32-bit `RGBA`** canvas (plus an optional sprite-box guide layer from `*_log.txt`) before editing:
```bash
# Editable copy of the original texture (unlocked RGBA + real transparency):
python cli.py make-template --orig work/afs/0995_pv_start_01.png --out work/templates

# Empty blank canvas (exact WxH + exact transparency mode):
python cli.py make-template --orig work/afs/0027_logo_SEGA.png --out work/templates --blank
```
*(In `Abrir_Kit.bat`, click **"4. Lienzo Editable (PS/GIMP)..."**.)*

---

## How to Export Correctly (Photoshop / GIMP / Krita)

| Asset Type | Mode in Editor | Recommended Export | Optimizer Mode |
|---|---|---|---|
| **UI, menus, buttons, `pv_start_*`, gameplay, results, gallery (`SGI*`)** | **RGBA** (transparent background) | Standard PNG (no interlacing) | Normal (`optimize-png` auto-fits `255 → 32` colors + keeps `sBIT` & `tRNS alpha==0`) |
| **Opaque logos on white bg** (e.g. `0027_logo_SEGA.png`) | **RGB** (pure `#FFFFFF` background) | Standard PNG | **`--4bit`** (16 curated vibrant colors, fits `<= ~9 KB`!) |
| **XMB wallpapers (`PIC1.PNG`)** | **RGB** (`480×272`) | Standard PNG | Normal (`optimize-png`) |
| **XMB overlay (`PIC0.PNG`) / icon (`ICON0.PNG`)** | **RGBA** (`310×180` / `144×80`) | Standard PNG | Normal (`optimize-png`) |

---

## What To Do If `optimize-png` Says `EXCEEDS ORIG SIZE`

1. **Check transparency:** look for the `[!] TIP: Original PNG has X transparent pixels` warning. Go back to your editor and erase/hide the solid background layer so unused areas are transparent (`alpha = 0`).
2. **Use flatter colors / fewer gradients:** heavy brush shading, photos, noise, and dithering compress poorly in indexed PNGs. Simplify backgrounds to clean cel-shaded or flat colors.
3. **Lower color count manually if needed:**
   ```bash
   python cli.py optimize-png --input edited.png --orig work/afs/0770_SGI01_99_00.png --out work/textures/0770_SGI01_99_00.png --colors 64
   ```
4. **For white-background logos** (`0027_logo_SEGA.png`):
   ```bash
   python cli.py optimize-png --input custom_logo.png --orig work/afs/0027_logo_SEGA.png --out work/textures/0027_logo_SEGA.png --4bit --art-split-x 196 --anchor FFCD35 --anchor AB1922
   ```
   - `--art-split-x`: X coordinate separating illustration (left) from black text (right), snapping text to crisp B/W.
   - `--anchor`: hex RGB colors to pin in the 16-color palette (e.g. important shirt/logo colors).

---

## Guía rápida en español
1. **Mantén el tamaño exacto (`W×H`)** de la imagen original de `work/afs/`.
2. **Conserva el nombre exacto con su prefijo AFS** al guardar en `work/textures/` (ej. `0770_SGI01_99_00.png`, no `Sin título-1.png`). La GUI ya lo rellena automáticamente al elegir el original.
3. **Exporta con transparencia (`RGBA`)** en Photoshop/GIMP si la imagen original tiene fondo transparente — si exportas en `RGB` opaco, el peso sube muchísimo y puede salir un recuadro sólido en el juego.
4. **El archivo final debe pesar `<=` que el original.** `optimize-png` ahora prueba automáticamente `255 → 32` colores (y `MAXCOVERAGE` cuando es opaca) y te avisa si faltó transparencia o el prefijo del nombre. Para logos sobre fondo blanco (`0027_logo_SEGA.png`), activa el **Modo logo 4-bit**.
