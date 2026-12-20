#!/usr/bin/env python3
"""
Beginner-friendly desktop GUI (Tkinter) for diva1-psp-translation-kit.
Zero extra dependencies — launches cleanly via `Abrir_Kit.bat` or `python gui.py`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

ROOT = Path(__file__).resolve().parent
SETTINGS_FILE = ROOT / "work" / "gui_settings.json"


class DivaKitGUI:
    def __init__(self, master: tk.Tk) -> None:
        self.master = master
        master.title("Project DIVA (PSP) — Translation Kit")
        master.geometry("860x680")
        master.minsize(780, 600)

        self.vars: dict[str, tk.StringVar] = {
            "iso": tk.StringVar(),
            "eboot": tk.StringVar(),
            "work": tk.StringVar(value=str(ROOT / "work")),
            "strings": tk.StringVar(value=str(ROOT / "work" / "texts" / "eboot_strings.json")),
            "lyrics": tk.StringVar(value=str(ROOT / "work" / "texts" / "lyrics.json")),
            "textures": tk.StringVar(value=str(ROOT / "work" / "textures")),
            "xmb": tk.StringVar(value=""),
            "charmap": tk.StringVar(value=str(ROOT / "charmaps" / "example_es.json")),
            "extra": tk.StringVar(value=""),
            "out_iso": tk.StringVar(value=str(ROOT / "out" / "ProjectDIVA_TRANSLATED.iso")),
        }
        self._load_settings()
        self.running = False
        self._build_ui()

    def _load_settings(self) -> None:
        if SETTINGS_FILE.is_file():
            try:
                data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
                for k, v in data.items():
                    if k in self.vars:
                        self.vars[k].set(str(v))
            except Exception:
                pass

    def _save_settings(self) -> None:
        try:
            SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
            SETTINGS_FILE.write_text(
                json.dumps({k: v.get() for k, v in self.vars.items()}, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception:
            pass

    def _build_ui(self) -> None:
        pad = {"padx": 8, "pady": 3}

        hdr = ttk.Frame(self.master)
        hdr.pack(fill="x", padx=10, pady=(10, 4))
        ttk.Label(hdr, text="Hatsune Miku: Project DIVA (PSP) — Translation Kit", font=("Segoe UI", 13, "bold")).pack(side="left")
        ttk.Button(hdr, text="Cómo obtener EBOOT_DEC.BIN (?)", command=self._show_eboot_help).pack(side="right")

        frm = ttk.LabelFrame(self.master, text="1. Rutas / Paths")
        frm.pack(fill="x", padx=10, pady=4)

        rows = [
            ("ISO original (.iso) *", "iso", "file", [("ISO", "*.iso"), ("All", "*.*")]),
            ("EBOOT descifrado (.BIN) *", "eboot", "file", [("BIN/ELF", "*.BIN;*.bin;*.elf"), ("All", "*.*")]),
            ("Carpeta de trabajo (work)", "work", "dir", None),
            ("JSON textos (menús/UI)", "strings", "file", [("JSON", "*.json"), ("All", "*.*")]),
            ("JSON letras (31 canciones)", "lyrics", "file", [("JSON", "*.json"), ("All", "*.*")]),
            ("Texturas editadas (PNGs AFS)", "textures", "dir", None),
            ("Imágenes XMB (opcional)", "xmb", "dir", None),
            ("Charmap (ej. ñ/Ñ, opcional)", "charmap", "file", [("JSON", "*.json"), ("All", "*.*")]),
            ("Config extra ASCII/anim (opcional)", "extra", "file", [("JSON", "*.json"), ("All", "*.*")]),
            ("ISO traducida de salida", "out_iso", "save", [("ISO", "*.iso")]),
        ]
        for r, (label, key, kind, ftypes) in enumerate(rows):
            ttk.Label(frm, text=label, width=30, anchor="w").grid(row=r, column=0, sticky="w", **pad)
            ttk.Entry(frm, textvariable=self.vars[key]).grid(row=r, column=1, sticky="ew", **pad)
            ttk.Button(frm, text="Buscar...", width=10, command=lambda k=key, kd=kind, ft=ftypes: self._browse(k, kd, ft)).grid(row=r, column=2, **pad)
        frm.columnconfigure(1, weight=1)

        btns = ttk.LabelFrame(self.master, text="2. Acciones paso a paso / Step-by-step actions")
        btns.pack(fill="x", padx=10, pady=6)

        self.action_buttons: list[ttk.Button] = []
        actions = [
            ("1. Extraer ISO", self.do_extract),
            ("2. Extraer Textos + Letras", self.do_extract_texts_lyrics),
            ("3. Parchear Fuentes (ñ/Ñ)", self.do_patch_fonts),
            ("4. Lienzo Editable (PS/GIMP)...", self.do_make_template_dialog),
            ("5. Optimizar PNG...", self.do_optimize_png_dialog),
            ("6. Verificar Todo (Anomalías)", self.do_verify),
            ("7. Compilar ISO Traducida", self.do_build),
        ]
        for idx, (text, cmd) in enumerate(actions):
            b = ttk.Button(btns, text=text, command=cmd)
            r, c = (idx // 4, idx % 4) if idx < 4 else (1, idx - 4)
            cs = 2 if idx == 6 else 1
            b.grid(row=r, column=c, columnspan=cs, sticky="ew", padx=6, pady=5)
            self.action_buttons.append(b)
        for c in range(4):
            btns.columnconfigure(c, weight=1)

        util = ttk.Frame(self.master)
        util.pack(fill="x", padx=10, pady=(0, 4))
        ttk.Button(util, text="Abrir carpeta work/", command=lambda: self._open_path(Path(self.vars["work"].get()))).pack(side="left", padx=(0, 6))
        ttk.Button(util, text="Abrir docs/", command=lambda: self._open_path(ROOT / "docs")).pack(side="left", padx=(0, 6))
        ttk.Button(util, text="Limpiar registro", command=self._clear_log).pack(side="right")

        log_frm = ttk.LabelFrame(self.master, text="Registro / Log")
        log_frm.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self.log = scrolledtext.ScrolledText(log_frm, wrap="word", font=("Consolas", 9), bg="#14181d", fg="#e6edf3", insertbackground="#e6edf3")
        self.log.pack(fill="both", expand=True, padx=4, pady=4)
        self._append_log("Listo. Selecciona tu ISO original y tu EBOOT_DEC.BIN descifrado para empezar.\n")

    def _browse(self, key: str, kind: str, ftypes) -> None:
        if kind == "dir":
            val = filedialog.askdirectory()
        elif kind == "save":
            val = filedialog.asksaveasfilename(defaultextension=".iso", filetypes=ftypes)
        else:
            val = filedialog.askopenfilename(filetypes=ftypes)
        if val:
            self.vars[key].set(val)
            self._save_settings()

    def _open_path(self, path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(path))
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])

    def _show_eboot_help(self) -> None:
        messagebox.showinfo(
            "Cómo obtener EBOOT_DEC.BIN descifrado",
            "El archivo EBOOT.BIN dentro de la ISO original viene cifrado (~PSP).\n\n"
            "1. Abre PPSSPP.\n"
            "2. Ve a Ajustes -> Herramientas -> Herramientas de desarrollador.\n"
            "3. Activa el volcado de EBOOT.BIN descifrado al iniciar el juego.\n"
            "4. Inicia tu ISO japonesa una vez y cierra PPSSPP.\n"
            "5. Busca el archivo descifrado (3,729,344 B) en memstick/PSP/SYSTEM/DUMP/.\n"
            "6. Desactiva esa opción de volcado y selecciona ese archivo en el campo 'EBOOT descifrado'.",
        )

    def _clear_log(self) -> None:
        self.log.delete("1.0", "end")

    def _append_log(self, text: str) -> None:
        self.log.insert("end", text)
        self.log.see("end")

    def _set_busy(self, busy: bool) -> None:
        self.running = busy
        state = "disabled" if busy else "normal"
        for b in self.action_buttons:
            b.configure(state=state)

    def _run_sequence(self, commands: list[list[str]], title: str) -> None:
        if self.running:
            return
        self._save_settings()
        self._set_busy(True)
        self._append_log(f"\n=== {title} ===\n")

        def worker() -> None:
            rc = 0
            for cmd in commands:
                self.master.after(0, self._append_log, f"> {' '.join(cmd)}\n")
                try:
                    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
                    proc = subprocess.Popen(
                        cmd,
                        cwd=str(ROOT),
                        env=env,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                    )
                    assert proc.stdout is not None
                    for line in proc.stdout:
                        self.master.after(0, self._append_log, line)
                    rc = proc.wait()
                except Exception as exc:
                    self.master.after(0, self._append_log, f"[ERROR] {exc}\n")
                    rc = 1
                if rc != 0:
                    break
            msg = f"=== FIN: {'OK' if rc == 0 else f'ERROR (código {rc})'} ===\n"
            self.master.after(0, self._append_log, msg)
            self.master.after(0, lambda: self._set_busy(False))

        threading.Thread(target=worker, daemon=True).start()

    def _require(self, *keys: str) -> bool:
        missing = [k for k in keys if not self.vars[k].get().strip()]
        if missing:
            messagebox.showwarning("Faltan rutas", f"Completa primero: {', '.join(missing)}")
            return False
        return True

    def do_extract(self) -> None:
        if not self._require("iso", "work"):
            return
        self._run_sequence(
            [[sys.executable, str(ROOT / "cli.py"), "extract", "--iso", self.vars["iso"].get(), "--out", self.vars["work"].get()]],
            "Extrayendo ISO",
        )

    def do_extract_texts_lyrics(self) -> None:
        if not self._require("eboot", "strings", "lyrics"):
            return
        self._run_sequence(
            [
                [sys.executable, str(ROOT / "cli.py"), "extract-texts", "--eboot", self.vars["eboot"].get(), "--out", self.vars["strings"].get()],
                [sys.executable, str(ROOT / "cli.py"), "extract-lyrics", "--eboot", self.vars["eboot"].get(), "--out", self.vars["lyrics"].get()],
            ],
            "Extrayendo Textos y Letras",
        )

    def do_patch_fonts(self) -> None:
        afs_dir = Path(self.vars["work"].get()) / "afs"
        if not afs_dir.is_dir():
            messagebox.showwarning("Falta work/afs", "Ejecuta primero '1. Extraer ISO'.")
            return
        self._run_sequence(
            [[sys.executable, str(ROOT / "cli.py"), "patch-fonts-es", "--afs-dir", str(afs_dir), "--out", self.vars["textures"].get()]],
            "Parcheando fuentes con ñ / Ñ",
        )

    def do_make_template_dialog(self) -> None:
        dlg = tk.Toplevel(self.master)
        dlg.title("Crear lienzo editable para Photoshop / GIMP / Krita")
        dlg.geometry("580x225")
        dlg.transient(self.master)

        v_orig = tk.StringVar()
        v_out = tk.StringVar(value=str(Path(self.vars["work"].get()) / "templates"))
        v_blank = tk.BooleanVar(value=False)
        v_guide = tk.BooleanVar(value=True)

        ttk.Label(
            dlg,
            text="Genera un PNG RGBA desbloqueado (sin paleta indexada) con tamaño exacto y transparencia real.\n"
                 "Si existe un *_log.txt emparejado, también crea una guía con las cajas de cada sprite.",
            foreground="#444",
        ).grid(row=0, column=0, columnspan=3, sticky="w", padx=8, pady=(8, 4))

        ttk.Label(dlg, text="PNG original (de work/afs):").grid(row=1, column=0, sticky="w", padx=8, pady=5)
        ttk.Entry(dlg, textvariable=v_orig).grid(row=1, column=1, sticky="ew", padx=6, pady=5)
        ttk.Button(dlg, text="...", width=4, command=lambda: v_orig.set(filedialog.askopenfilename(filetypes=[("PNG", "*.png")]) or v_orig.get())).grid(row=1, column=2, padx=8)

        ttk.Label(dlg, text="Guardar lienzo en carpeta:").grid(row=2, column=0, sticky="w", padx=8, pady=5)
        ttk.Entry(dlg, textvariable=v_out).grid(row=2, column=1, sticky="ew", padx=6, pady=5)
        ttk.Button(dlg, text="...", width=4, command=lambda: v_out.set(filedialog.askdirectory() or v_out.get())).grid(row=2, column=2, padx=8)

        ttk.Checkbutton(dlg, text="Lienzo en blanco (sin la textura original, solo el tamaño y alfa exactos)", variable=v_blank).grid(row=3, column=0, columnspan=3, sticky="w", padx=8, pady=2)
        ttk.Checkbutton(dlg, text="Generar guía de sprites (*_guide.png) si hay *_log.txt", variable=v_guide).grid(row=4, column=0, columnspan=3, sticky="w", padx=8, pady=2)

        def run_tpl() -> None:
            if not v_orig.get().strip():
                messagebox.showwarning("Falta archivo", "Selecciona el PNG original de work/afs/.", parent=dlg)
                return
            cmd = [sys.executable, str(ROOT / "cli.py"), "make-template", "--orig", v_orig.get(), "--out", v_out.get()]
            if v_blank.get():
                cmd.append("--blank")
            if not v_guide.get():
                cmd.append("--no-guide")
            dlg.destroy()
            self._run_sequence([cmd], "Creando lienzo editable")

        ttk.Button(dlg, text="Generar lienzo", command=run_tpl).grid(row=5, column=1, pady=10)
        dlg.columnconfigure(1, weight=1)

    def do_optimize_png_dialog(self) -> None:
        dlg = tk.Toplevel(self.master)
        dlg.title("Optimizar PNG para PSP")
        dlg.geometry("600x290")
        dlg.transient(self.master)

        v_in = tk.StringVar()
        v_orig = tk.StringVar()
        v_out = tk.StringVar()
        v_4bit = tk.BooleanVar(value=False)
        v_split = tk.StringVar(value="0")

        ttk.Label(
            dlg,
            text="Regla: mismo tamaño (WxH), exportar con transparencia (RGBA) si la original la tiene,\n"
                 "y guardar en work/textures/ manteniendo el mismo nombre (ej. 0770_SGI01_99_00.png).",
            foreground="#444",
        ).grid(row=0, column=0, columnspan=3, sticky="w", padx=8, pady=(8, 4))

        def pick_orig() -> None:
            val = filedialog.askopenfilename(filetypes=[("PNG", "*.png")])
            if val:
                v_orig.set(val)
                # Auto-fill output path with exact required AFS filename!
                out_default = Path(self.vars["textures"].get()) / Path(val).name
                v_out.set(str(out_default))

        ttk.Label(dlg, text="PNG editado (Photoshop/GIMP):").grid(row=1, column=0, sticky="w", padx=8, pady=5)
        ttk.Entry(dlg, textvariable=v_in).grid(row=1, column=1, sticky="ew", padx=6, pady=5)
        ttk.Button(dlg, text="...", width=4, command=lambda: v_in.set(filedialog.askopenfilename(filetypes=[("PNG", "*.png")]) or v_in.get())).grid(row=1, column=2, padx=8)

        ttk.Label(dlg, text="PNG original (de work/afs):").grid(row=2, column=0, sticky="w", padx=8, pady=5)
        ttk.Entry(dlg, textvariable=v_orig).grid(row=2, column=1, sticky="ew", padx=6, pady=5)
        ttk.Button(dlg, text="...", width=4, command=pick_orig).grid(row=2, column=2, padx=8)

        ttk.Label(dlg, text="Guardar en (nombre exacto AFS):").grid(row=3, column=0, sticky="w", padx=8, pady=5)
        ttk.Entry(dlg, textvariable=v_out).grid(row=3, column=1, sticky="ew", padx=6, pady=5)
        ttk.Button(dlg, text="...", width=4, command=lambda: v_out.set(filedialog.asksaveasfilename(defaultextension=".png", filetypes=[("PNG", "*.png")]) or v_out.get())).grid(row=3, column=2, padx=8)

        ttk.Checkbutton(dlg, text="Modo logo 4-bit (16 colores curados, ideal para 0027_logo_SEGA.png)", variable=v_4bit).grid(row=4, column=0, columnspan=3, sticky="w", padx=8, pady=4)
        ttk.Label(dlg, text="División texto X (opcional, 0=off):").grid(row=5, column=0, sticky="w", padx=8)
        ttk.Entry(dlg, textvariable=v_split, width=8).grid(row=5, column=1, sticky="w", padx=6)

        def run_opt() -> None:
            if not (v_in.get() and v_orig.get() and v_out.get()):
                messagebox.showwarning("Faltan archivos", "Selecciona los 3 archivos PNG.", parent=dlg)
                return
            cmd = [sys.executable, str(ROOT / "cli.py"), "optimize-png", "--input", v_in.get(), "--orig", v_orig.get(), "--out", v_out.get()]
            if v_4bit.get():
                cmd += ["--4bit", "--art-split-x", v_split.get() or "0"]
            dlg.destroy()
            self._run_sequence([cmd], "Optimizando PNG")

        ttk.Button(dlg, text="Optimizar y guardar", command=run_opt).grid(row=6, column=1, pady=10)
        dlg.columnconfigure(1, weight=1)

    def _add_opt_args(self, cmd: list[str], include_textures: bool = True) -> None:
        if self.vars["strings"].get().strip() and Path(self.vars["strings"].get()).is_file():
            cmd += ["--strings", self.vars["strings"].get()]
        if self.vars["lyrics"].get().strip() and Path(self.vars["lyrics"].get()).is_file():
            cmd += ["--lyrics", self.vars["lyrics"].get()]
        if self.vars["charmap"].get().strip() and Path(self.vars["charmap"].get()).is_file():
            cmd += ["--charmap", self.vars["charmap"].get()]
        if self.vars["extra"].get().strip() and Path(self.vars["extra"].get()).is_file():
            cmd += ["--extra", self.vars["extra"].get()]
        if include_textures:
            if self.vars["textures"].get().strip() and Path(self.vars["textures"].get()).is_dir():
                cmd += ["--textures", self.vars["textures"].get()]
            if self.vars["xmb"].get().strip() and Path(self.vars["xmb"].get()).is_dir():
                cmd += ["--xmb", self.vars["xmb"].get()]

    def do_verify(self) -> None:
        cmd = [sys.executable, str(ROOT / "verify_all.py"), "--verbose"]
        if self.vars["iso"].get().strip():
            cmd += ["--iso", self.vars["iso"].get()]
        if self.vars["eboot"].get().strip():
            cmd += ["--eboot", self.vars["eboot"].get()]
        self._add_opt_args(cmd, include_textures=True)
        if self.vars["out_iso"].get().strip() and Path(self.vars["out_iso"].get()).is_file():
            cmd += ["--out-iso", self.vars["out_iso"].get()]
        self._run_sequence([cmd], "Verificando todo (detección de anomalías)")

    def do_build(self) -> None:
        if not self._require("iso", "eboot", "out_iso"):
            return
        cmd = [sys.executable, str(ROOT / "cli.py"), "build", "--iso", self.vars["iso"].get(), "--eboot", self.vars["eboot"].get(), "--out", self.vars["out_iso"].get()]
        self._add_opt_args(cmd, include_textures=True)
        self._run_sequence([cmd], "Compilando ISO traducida")


def main() -> int:
    root = tk.Tk()
    DivaKitGUI(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
