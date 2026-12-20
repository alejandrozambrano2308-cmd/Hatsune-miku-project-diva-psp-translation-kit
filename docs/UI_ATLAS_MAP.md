# UI & Font Texture Atlas Map — *Hatsune Miku: Project DIVA* (`ULJM05472` v1.01)

All textures live in `PSP_GAME/USRDIR/media/afs/DivaDataList.afs` (except XMB assets in ISO root `PSP_GAME/`). Every PNG atlas is paired with a `*_log.txt` descriptor:
```text
<image_name.png>
<width> * <height>
<sprite_count>
<sprite_name.png> <x> <y> <w> <h>
...
```

> **Rule:** Keep every replaced PNG strictly `<= orig_size` (TOC intact) and preserve `sBIT` and `tRNS alpha == 0` when present in `ORIG`.

---

## 1. Fonts (4-bit Indexed `P + sBIT + tRNS`)
| AFS # | File | Size | Orig Bytes | Notes |
|---:|---|---:|---:|---|
| `10` | `0010_font01.png` | `512×512` | 61,693 | Main outlined font (`8×16` half-width cells). Idx `6`=transp, `7`=white, `2`=outline. |
| `14` | `0014_font12dot_01.png` | `512×512` | 32,235 | Small font (`6×12` half-width cells). Idx `0`=transp, `7`=white, `5`=soft white. |

---

## 2. Title, Headers, Loading & Button Bars
| AFS # | File | Size | Orig Bytes | Key Sprites / Regions |
|---:|---|---:|---:|---|
| `19` | `0019_menu_basic.png` | `256×256` | 9,637 | `basic_flwin_{resume,retry,return}` `(0/47/86, 161, 47/39/47, 12)`, `basic_btninfo_*` (`y=173..201`). |
| `21` | `0021_menu_basic03.png` | `64×64` | 2,816 | `basic_achivement.png` **`(0, 57, 46, 5)`** (tiny 5-px-tall bitmap label!). |
| `25` | `0025_menu_basic02.png` | `512×256` | 14,114 | 58 bottom-bar button hint labels (keep PSP button icons untouched!). |
| `37` | `0037_loading.png` | `64×32` | 1,082 | 8 tiles of `16×16` (`4×2` grid) used by `NOW LOADING` animation (`0x36D874` / `0x36D89C`). |
| `46` | `0046_title.png` | `512×256` | 10,743 | `new_game00/01`, `load_game00/01`, `adhoc_mode00/01`, `press01` (`(0,32,208,32)`), `maintitle`. |
| `54` | `0054_menu_title_adhok.png` | `512×128` | 10,062 | Ad Hoc mode header banner. |
| `88` | `0088_menu_title_home.png` | `512×128` | 8,726 | Home / Free Play header banner. |
| `90` | `0090_menu_title_myroom.pn.png` | `512×128` | 8,847 | DIVA Room header banner. |
| `1369` | `1369_menu_title_edit.png` | `512×128` | 10,003 | Edit Mode header banner. |
| `1705` | `1705_menu_title_gallery.p.png` | `512×128` | 9,951 | Gallery / Visual Library header banner. |

---

## 3. Pre-Song Screens — 37 Identical Atlas Layouts (`pv_start_*`)
- **AFS `#995..#1065` (odd indices):** `pv_start_01.png` .. `pv_start_36.png` (`512×512`, ~11.5–13.1 KB each)
- **AFS `#1067`:** `pv_start_edit.pn.png` (`512×512`, 11,118 B)
- **Paired descriptors:** `#994..#1064` (even) + `#1066`.

Exact shared sprite boxes across **all 37** atlases:
| Sprite | Box `(x, y, w, h)` | Original Text | Notes |
|---|---|---|---|
| `info.png` | `(0, 352, 96, 80)` | High Score / MAX Combo / Clear Count | 3 rows: `y=360..376`, `386..403`, `414..431` |
| `pv_title.png` | `(96, 368, 128, 16)` | PV Watch Mode | Edit atlas uses View Edit |
| `edit_title.png` | `(96, 384, 128, 16)` | Edit Play | |
| **`start.png`** | **`(96, 400, 64, 16)`** | **`START`** | Bottom-right `◯` button prompt |
| **`return.png`** | **`(160, 400, 72, 16)`** | **`RETURN`** | Bottom-right `×` button prompt |
| `se_on.png` | `(96, 416, 120, 16)` | Button SFX `◄ ON ►` | Only erase `x=96..151` to keep `◄ ON ►` intact! |
| `se_off.png` | `(96, 432, 120, 16)` | Button SFX `◄ OFF ►` | Only erase `x=96..151` to keep `◄ OFF ►` intact! |
| `difficulty_easy.png` | `(0, 432, 96, 24)` | `EASY` | Cyan `#33DDBB` |
| `difficulty_normal.png` | `(0, 456, 96, 24)` | `NORMAL` | Cyan `#33DDBB` |
| `difficulty_hard.png` | `(0, 480, 96, 24)` | `HARD` | Cyan `#33DDBB` |

*(Song titles & `作詞 & 作曲 :` composer credits live baked inside each `pv_start_*.png` `title.png` region `(0, 272, 480, 80)`.)*

---

## 4. Gameplay & Results
| AFS # | File | Size | Orig Bytes | Key Sprites / Regions |
|---:|---|---:|---:|---|
| `991` | `0991_pv_sprite01.png` | `512×256` | 17,680 | Rhythm judgments (`COOL / FINE / SAFE / SAD / WORST`). |
| `993` | `0993_pv_num.png` | `512×256` | 11,373 | `CHANCE TIME` start/end banners (preserve center `CHANCE TIME` icon!). |
| `1069` | `1069_menu_result.png` | `512×256` | 13,899 | Header `RESULT`, button hints, Ranks (`y=72..232`: `PERFECT/GREAT/CHEAP/MISS/STANDARD`, 2 animation rows each), `CLEAR!!/NOT CLEAR..` `(196,92,211,46)`, `EASY/NORMAL/HARD` `(325,168/180/192,75,12)`. *Tip: cap to ~224 colors if close to 13,899 B.* |
| `1071` | `1071_result_win_nm.png` | `256×256` | 13,445 | Normal results table labels (`x=12..106`, `y=56..146` judgments + `SCORE` at `y=188..210`). Keep colons `x>=107` and `COMBO`/`CHANCE TIME` rows! |
| `1073` | `1073_result_win_edit.png` | `256×256` | 13,303 | Same as `1071` + top `EDIT PLAY` bar `(30, 28, 180, 20)`. |

---

## 5. Edit Mode UI
| AFS # | File | Size | Orig Bytes | Notes |
|---:|---|---:|---:|---|
| `1372` | `1372_edit.png` | `512×512` | 67,753 | Memory labels `(302,169,60,14)` & `(302,207,60,14)`. |
| `1374` | `1374_edit_rhythm.png` | `512×512` | 24,123 | `What is BPM?` buttons `(148,374,86,28)` & `(148,420,86,28)`. |
| `1376` | `1376_edit_button.png` | `512×512` | 28,705 | Preview buttons, Rhythm/Target/Stage tabs, Model/Face/Motion/BG/Camera tabs, measure slider labels (`1..200`), start/end camera prompts. *(No `sBIT` in ORIG; keep `tRNS alpha==0`!)* |

---

## 6. Startup Logos & XMB Images (Optional Custom Credits)
| Location | File | Size | Orig Bytes | Notes |
|---|---|---:|---:|---|
| AFS `#27` | `0027_logo_SEGA.png` | `512×512` | 9,114 | Opaque indexed (`no tRNS`, `sBIT`). Displayed 1:1 cropped vertically (`~y=120..392`). Use `cli.py optimize-png --4bit` for vibrant 16-color custom art! |
| AFS `#1728` | `1728_logo_Crypton_sr.png` | `256×64` | 2,798 | Indexed `P + sBIT + tRNS`. |
| AFS `#1730` | `1730_logo_PIAPRO_sr.png` | `256×64` | 2,091 | Indexed `P + sBIT + tRNS`. |
| ISO root | `PSP_GAME/ICON0.PNG` | `144×80` | varies | XMB icon. |
| ISO root | `PSP_GAME/PIC0.PNG` | `310×180` | 13,861 | XMB overlay banner (RGBA). |
| ISO root | `PSP_GAME/PIC1.PNG` | `480×272` | 155,230 | XMB wallpaper (RGB). |

---

## 7. Optional Untouched / Manual-Only Textures
- `AFS #366` `0366_free_thum1.png` (`512×512`, 133,707 B) — 4 stylized song thumbnails.
- `AFS #1075` `start.png` — startup graphic.
- `AFS #1691` `1691_layout_thum1.png` (`512×512`, 68,886 B) — room layout thumbnails.
