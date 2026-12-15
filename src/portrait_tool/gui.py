"""The app window (Tkinter, no extra dependencies beyond Pillow)."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import tkinter as tk
import traceback
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

from . import __version__, game, imaging
from .catalog import Catalog, Hero
from .project import Project, Replacement, build_vpk
from .slots import SLOT_BY_ID, SLOTS

IMAGE_TYPES = [("Pictures", "*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tga"), ("All files", "*.*")]
BUNDLE_TYPES = [("Portrait project", "*.dlportraits"), ("All files", "*.*")]
PORTRAIT_SLOTS = ("card", "card_critical", "card_gloat", "small", "minimap", "topbar")

BG = "#16171c"
PANEL = "#1f2128"
CARD = "#272a33"
FG = "#e8e6e3"
MUTED = "#9a9ca5"
ACCENT = "#d9a45b"
THUMB = (150, 150)


def app_dir() -> Path:
    base = Path(os.environ.get("APPDATA") or Path.home() / ".config")
    d = base / "deadlock-portrait-tool"
    (d / "images").mkdir(parents=True, exist_ok=True)
    return d


class Settings:
    def __init__(self) -> None:
        self.path = app_dir() / "settings.json"
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}

    def get(self, k, default=None):
        return self.data.get(k, default)

    def set(self, k, v) -> None:
        self.data[k] = v
        self.path.write_text(json.dumps(self.data, indent=1), encoding="utf-8")


def store_image(src: str) -> str:
    """Copy a chosen picture into the app's library so the project survives the original moving."""
    data = Path(src).read_bytes()
    dest = app_dir() / "images" / (hashlib.sha1(data).hexdigest()[:16] + Path(src).suffix.lower())
    if not dest.exists():
        dest.write_bytes(data)
    return str(dest)


# --------------------------------------------------------------------------- adjust dialog


class AdjustDialog(tk.Toplevel):
    """Position a picture inside one portrait slot, with a live preview."""

    BOX = (380, 380)

    def __init__(self, app: "App", hero: Hero, slot_id: str, rep: Replacement):
        super().__init__(app.root)
        self.app, self.hero, self.slot_id, self.rep = app, hero, slot_id, rep
        self.title(f"Adjust: {hero.name} / {SLOT_BY_ID[slot_id].label}")
        self.configure(bg=BG)
        self.transient(app.root)
        self.resizable(False, False)
        main = hero.images[slot_id]
        self.target = app.catalog.size_of(main)
        self.src = imaging.load_image(rep.image)
        self.p = imaging.Placement(**rep.placement.to_dict())

        left = tk.Frame(self, bg=BG)
        left.pack(side="left", padx=14, pady=14)
        tk.Label(left, text="Your picture (drag to move, scroll to zoom)", bg=BG, fg=MUTED).pack(anchor="w")
        self.canvas = tk.Canvas(left, width=self.BOX[0], height=self.BOX[1], bg=PANEL, highlightthickness=0)
        self.canvas.pack(pady=(4, 0))
        self.canvas.bind("<ButtonPress-1>", self._drag_start)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.canvas.bind("<Button-4>", lambda e: self._zoom_by(1.1))
        self.canvas.bind("<Button-5>", lambda e: self._zoom_by(1 / 1.1))
        tk.Label(left, text=f"Final size in game: {self.target[0]} x {self.target[1]} px", bg=BG, fg=MUTED).pack(
            anchor="w", pady=(4, 0)
        )

        right = tk.Frame(self, bg=BG)
        right.pack(side="left", fill="y", padx=(0, 14), pady=14)
        tk.Label(right, text="Original", bg=BG, fg=MUTED).pack(anchor="w")
        self.orig = tk.Label(right, bg=PANEL)
        self.orig.pack(anchor="w", pady=(4, 12))
        stock = app.catalog.stock_image(main)
        if stock is not None:
            self._orig_img = ImageTk.PhotoImage(imaging.preview(stock, (160, 160)))
            self.orig.configure(image=self._orig_img)

        tk.Label(right, text="How to fit", bg=BG, fg=FG).pack(anchor="w")
        self.mode = tk.StringVar(value=self.p.mode)
        for key, label in imaging.MODES.items():
            ttk.Radiobutton(right, text=label, value=key, variable=self.mode, command=self._changed).pack(anchor="w")

        self.zoom = tk.DoubleVar(value=self.p.zoom)
        self.pan_x = tk.DoubleVar(value=self.p.pan_x)
        self.pan_y = tk.DoubleVar(value=self.p.pan_y)
        for text, var, lo, hi in (
            ("Zoom", self.zoom, 0.3, 4.0),
            ("Left / right", self.pan_x, -1.0, 1.0),
            ("Up / down", self.pan_y, -1.0, 1.0),
        ):
            tk.Label(right, text=text, bg=BG, fg=FG).pack(anchor="w", pady=(10, 0))
            ttk.Scale(right, from_=lo, to=hi, variable=var, command=lambda _v: self._changed(), length=200).pack(
                anchor="w"
            )

        btns = tk.Frame(right, bg=BG)
        btns.pack(side="bottom", fill="x", pady=(16, 0))
        ttk.Button(btns, text="Reset position", command=self._reset).pack(side="left")
        ttk.Button(btns, text="Done", style="Accent.TButton", command=self.destroy).pack(side="right")
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self._render()
        self.grab_set()

    def _sync(self) -> None:
        self.p.mode = self.mode.get()
        self.p.zoom = round(self.zoom.get(), 3)
        self.p.pan_x = round(self.pan_x.get(), 3)
        self.p.pan_y = round(self.pan_y.get(), 3)
        self.rep.placement = imaging.Placement(**self.p.to_dict())

    def _changed(self) -> None:
        self._sync()
        self._render()
        self.app.on_project_changed()

    def _render(self) -> None:
        fitted = imaging.fit(self.src, self.target, self.p)
        view = imaging.preview(fitted, self.BOX)
        self._view_scale = view.width / self.target[0]
        self._img = ImageTk.PhotoImage(view)
        self.canvas.delete("all")
        self.canvas.create_image(self.BOX[0] // 2, self.BOX[1] // 2, image=self._img)

    def _reset(self) -> None:
        self.zoom.set(1.0)
        self.pan_x.set(0.0)
        self.pan_y.set(0.0)
        self._changed()

    def _drag_start(self, e) -> None:
        self._last = (e.x, e.y)

    def _drag(self, e) -> None:
        dx, dy = e.x - self._last[0], e.y - self._last[1]
        self._last = (e.x, e.y)
        w = self.target[0] * self._view_scale
        h = self.target[1] * self._view_scale
        self.pan_x.set(max(-1.0, min(1.0, self.pan_x.get() - 2 * dx / max(w, 1))))
        self.pan_y.set(max(-1.0, min(1.0, self.pan_y.get() - 2 * dy / max(h, 1))))
        self._changed()

    def _wheel(self, e) -> None:
        self._zoom_by(1.1 if e.delta > 0 else 1 / 1.1)

    def _zoom_by(self, f: float) -> None:
        self.zoom.set(max(0.3, min(4.0, self.zoom.get() * f)))
        self._changed()


# --------------------------------------------------------------------------- main window


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.settings = Settings()
        self.catalog: Catalog | None = None
        self.paths: game.GamePaths | None = None
        self.project = Project()
        self.autosave = app_dir() / "autosave.json"
        self.hero: Hero | None = None
        self._thumbs: dict = {}
        self._busy = False

        root.title(f"Deadlock Portrait Tool {__version__}")
        root.configure(bg=BG)
        root.geometry("1180x760")
        root.minsize(980, 640)
        self._style()
        self._build()
        self._load_autosave()
        root.after(50, self._find_game)

    # ---- look ----
    def _style(self) -> None:
        s = ttk.Style(self.root)
        s.theme_use("clam")
        s.configure(".", background=BG, foreground=FG, fieldbackground=PANEL, bordercolor=CARD)
        s.configure("TButton", background=CARD, foreground=FG, padding=(10, 5), borderwidth=0)
        s.map("TButton", background=[("active", "#353945"), ("disabled", PANEL)], foreground=[("disabled", MUTED)])
        s.configure("Small.TButton", padding=(8, 3), width=0)
        s.configure("Accent.TButton", background=ACCENT, foreground="#1a1a1a")
        s.map("Accent.TButton", background=[("active", "#e8b873"), ("disabled", PANEL)])
        s.configure("TCheckbutton", background=BG, foreground=MUTED)
        s.map("TCheckbutton", background=[("active", BG)])
        s.configure("TRadiobutton", background=BG, foreground=FG)
        s.map("TRadiobutton", background=[("active", BG)])
        s.configure("TEntry", foreground=FG, insertcolor=FG)
        s.configure("Vertical.TScrollbar", background=CARD, troughcolor=PANEL, arrowcolor=MUTED)

    def _build(self) -> None:
        top = tk.Frame(self.root, bg=PANEL)
        top.pack(fill="x")
        tk.Label(top, text="Deadlock folder:", bg=PANEL, fg=MUTED).pack(side="left", padx=(12, 4), pady=8)
        self.game_label = tk.Label(top, text="looking...", bg=PANEL, fg=FG)
        self.game_label.pack(side="left")
        ttk.Button(top, text="Change...", command=self._pick_game).pack(side="left", padx=8)
        ttk.Button(top, text="Help", command=self._help).pack(side="right", padx=12)

        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True)

        # hero list
        left = tk.Frame(body, bg=BG, width=240)
        left.pack(side="left", fill="y", padx=(12, 6), pady=12)
        left.pack_propagate(False)
        tk.Label(left, text="1. Pick a hero", bg=BG, fg=ACCENT, font=("Segoe UI", 11, "bold")).pack(anchor="w")
        self.search = tk.StringVar()
        self.search.trace_add("write", lambda *_: self._fill_heroes())
        tk.Label(left, text="Search:", bg=BG, fg=MUTED).pack(anchor="w", pady=(6, 0))
        ent = ttk.Entry(left, textvariable=self.search)
        ent.pack(fill="x", pady=(2, 6))
        lf = tk.Frame(left, bg=BG)
        lf.pack(fill="both", expand=True)
        self.hero_list = tk.Listbox(
            lf, bg=PANEL, fg=FG, selectbackground=ACCENT, selectforeground="#111", activestyle="none",
            highlightthickness=0, borderwidth=0, font=("Segoe UI", 10),
        )
        sb = ttk.Scrollbar(lf, orient="vertical", command=self.hero_list.yview)
        self.hero_list.configure(yscrollcommand=sb.set)
        self.hero_list.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.hero_list.bind("<<ListboxSelect>>", self._on_hero_select)
        self.show_unreleased = tk.BooleanVar(value=False)
        ttk.Checkbutton(left, text="Show unreleased heroes", variable=self.show_unreleased,
                        command=self._fill_heroes).pack(anchor="w", pady=(6, 0))
        self._list_keys: list[str] = []

        # slots
        center = tk.Frame(body, bg=BG)
        center.pack(side="left", fill="both", expand=True, padx=(6, 12), pady=12)
        head = tk.Frame(center, bg=BG)
        head.pack(fill="x")
        self.hero_title = tk.Label(head, text="2. Choose pictures", bg=BG, fg=ACCENT, font=("Segoe UI", 11, "bold"))
        self.hero_title.pack(side="left")
        self.reset_hero_btn = ttk.Button(head, text="Reset this hero", command=self._reset_hero)
        self.reset_hero_btn.pack(side="right")
        self.all_btn = ttk.Button(head, text="Use one picture for all portraits...", command=self._pick_all)
        self.all_btn.pack(side="right", padx=6)
        tk.Label(center, text="Click a picture to replace it. Use Adjust to move or zoom it.",
                 bg=BG, fg=MUTED).pack(anchor="w", pady=(2, 8))
        self.grid = tk.Frame(center, bg=BG)
        self.grid.pack(fill="both", expand=True)

        # bottom bar
        bottom = tk.Frame(self.root, bg=PANEL)
        bottom.pack(fill="x", side="bottom")
        tk.Label(bottom, text="3. Export", bg=PANEL, fg=ACCENT, font=("Segoe UI", 11, "bold")).pack(
            side="left", padx=(12, 8), pady=10
        )
        self.count_label = tk.Label(bottom, text="", bg=PANEL, fg=MUTED)
        self.count_label.pack(side="left")
        self.uninstall_btn = ttk.Button(bottom, text="Uninstall", command=self._uninstall)
        self.uninstall_btn.pack(side="right", padx=(4, 12))
        self.install_btn = ttk.Button(bottom, text="Install into Deadlock", style="Accent.TButton", command=self._install)
        self.install_btn.pack(side="right", padx=4)
        self.export_btn = ttk.Button(bottom, text="Export VPK...", command=self._export)
        self.export_btn.pack(side="right", padx=4)
        ttk.Button(bottom, text="Open project...", command=self._open_bundle).pack(side="right", padx=4)
        ttk.Button(bottom, text="Save project...", command=self._save_bundle).pack(side="right", padx=4)
        ttk.Button(bottom, text="Start over", command=self._start_over).pack(side="right", padx=4)
        self.status = tk.Label(self.root, text="", bg=BG, fg=MUTED, anchor="w")
        self.status.pack(fill="x", side="bottom", padx=12)
        self._update_counts()

    # ---- game discovery ----
    def _find_game(self) -> None:
        saved = self.settings.get("game_root")
        root = Path(saved) if saved and game.is_deadlock_root(Path(saved)) else game.find_deadlock_root()
        if root is None:
            self.game_label.configure(text="not found - click Change... and pick your Deadlock folder")
            return
        self._set_game(root)

    def _pick_game(self) -> None:
        d = filedialog.askdirectory(title="Pick your Deadlock folder (the one that contains 'game')")
        if not d:
            return
        p = Path(d)
        for cand in (p, p.parent, p.parent.parent):
            if game.is_deadlock_root(cand):
                self._set_game(cand)
                return
        messagebox.showerror("Not a Deadlock folder",
                             "That folder doesn't look like Deadlock.\n\nPick the folder named 'Deadlock' "
                             "inside steamapps/common.")

    def _set_game(self, root: Path) -> None:
        try:
            paths = game.GamePaths(root)
            self.catalog = Catalog(paths)
            self.paths = paths
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Could not read Deadlock", f"{e}")
            return
        self.settings.set("game_root", str(root))
        self.game_label.configure(text=str(root))
        self._thumbs.clear()
        self._fill_heroes()
        if self.hero is None and self._list_keys:
            self.hero_list.selection_set(0)
            self._on_hero_select()
        self._update_counts()

    # ---- hero list ----
    def _fill_heroes(self) -> None:
        if not self.catalog:
            return
        q = self.search.get().strip().lower()
        self.hero_list.delete(0, "end")
        self._list_keys = []
        for h in self.catalog.heroes:
            if not h.released and not self.show_unreleased.get():
                continue
            if q and q not in h.name.lower() and q not in h.key:
                continue
            n = len(self.project.heroes.get(h.key, {}))
            self.hero_list.insert("end", f"{h.name}   ({n} changed)" if n else h.name)
            if n:
                self.hero_list.itemconfigure("end", fg=ACCENT)
            self._list_keys.append(h.key)
            if self.hero and h.key == self.hero.key:
                self.hero_list.selection_set("end")

    def _on_hero_select(self, _e=None) -> None:
        sel = self.hero_list.curselection()
        if not sel or not self.catalog:
            return
        self.hero = self.catalog.by_key[self._list_keys[sel[0]]]
        self._draw_slots()

    # ---- slot cards ----
    def _thumb(self, hero: Hero, slot_id: str) -> ImageTk.PhotoImage | None:
        rep = self.project.get(hero.key, slot_id)
        main = hero.images[slot_id]
        key = (main, rep.image if rep else None, json.dumps(rep.placement.to_dict()) if rep else None)
        if key in self._thumbs:
            return self._thumbs[key]
        try:
            if rep:
                w, h = self.catalog.size_of(main)
                # Fit at a reduced size for speed; same aspect as the real slot.
                s = min(1.0, 400 / max(w, h))
                img = imaging.fit(imaging.load_image(rep.image), (max(1, round(w * s)), max(1, round(h * s))),
                                  rep.placement)
            else:
                img = self.catalog.stock_image(main)
                if img is None:
                    return None
            photo = ImageTk.PhotoImage(imaging.preview(img, THUMB))
        except Exception:  # noqa: BLE001
            return None
        self._thumbs[key] = photo
        return photo

    def _draw_slots(self) -> None:
        for w in self.grid.winfo_children():
            w.destroy()
        hero = self.hero
        if not hero or not self.catalog:
            return
        self.hero_title.configure(text=f"2. Choose pictures for {hero.name}")
        cols = 4
        for i, slot in enumerate(self.catalog.slots_for(hero)):
            rep = self.project.get(hero.key, slot.id)
            card = tk.Frame(self.grid, bg=CARD, highlightthickness=2,
                            highlightbackground=ACCENT if rep else CARD)
            card.grid(row=i // cols, column=i % cols, padx=6, pady=6, sticky="nsew")
            self.grid.columnconfigure(i % cols, weight=1, uniform="c")
            tk.Label(card, text=slot.label + ("  (changed)" if rep else ""), bg=CARD,
                     fg=ACCENT if rep else FG, font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=8, pady=(6, 0))
            tk.Label(card, text=slot.where, bg=CARD, fg=MUTED, wraplength=200, justify="left",
                     font=("Segoe UI", 8)).pack(anchor="w", padx=8)
            pic = tk.Label(card, bg=PANEL, width=THUMB[0], height=THUMB[1], cursor="hand2")
            photo = self._thumb(hero, slot.id)
            if photo:
                pic.configure(image=photo)
                pic.image = photo
            pic.pack(padx=8, pady=6)
            pic.bind("<Button-1>", lambda _e, s=slot.id: self._pick(s))
            row = tk.Frame(card, bg=CARD)
            row.pack(fill="x", padx=8, pady=(0, 8))
            ttk.Button(row, text="Choose...", style="Small.TButton", command=lambda s=slot.id: self._pick(s)).pack(side="left")
            if rep:
                ttk.Button(row, text="Adjust", style="Small.TButton", command=lambda s=slot.id: self._adjust(s)).pack(side="left", padx=4)
                ttk.Button(row, text="Reset", style="Small.TButton", command=lambda s=slot.id: self._reset(s)).pack(side="left")

    def _pick(self, slot_id: str) -> None:
        f = filedialog.askopenfilename(title="Choose a picture", filetypes=IMAGE_TYPES,
                                       initialdir=self.settings.get("last_dir"))
        if not f:
            return
        self.settings.set("last_dir", str(Path(f).parent))
        try:
            imaging.load_image(f)
            stored = store_image(f)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Can't open picture", f"That file couldn't be opened as a picture.\n\n{e}")
            return
        rep = Replacement(stored)
        self.project.set(self.hero.key, slot_id, rep)
        self.on_project_changed()
        self._adjust(slot_id)

    def _adjust(self, slot_id: str) -> None:
        rep = self.project.get(self.hero.key, slot_id)
        if rep:
            dlg = AdjustDialog(self, self.hero, slot_id, rep)
            self.root.wait_window(dlg)
            self.on_project_changed()

    def _reset(self, slot_id: str) -> None:
        self.project.clear(self.hero.key, slot_id)
        self.on_project_changed()

    def _reset_hero(self) -> None:
        if self.hero and self.hero.key in self.project.heroes:
            self.project.clear(self.hero.key)
            self.on_project_changed()

    def _pick_all(self) -> None:
        if not self.hero:
            return
        f = filedialog.askopenfilename(title="Choose one picture for all portraits", filetypes=IMAGE_TYPES,
                                       initialdir=self.settings.get("last_dir"))
        if not f:
            return
        self.settings.set("last_dir", str(Path(f).parent))
        try:
            imaging.load_image(f)
            stored = store_image(f)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Can't open picture", str(e))
            return
        for sid in PORTRAIT_SLOTS:
            if sid in self.hero.images:
                self.project.set(self.hero.key, sid, Replacement(stored))
        self.on_project_changed()

    def on_project_changed(self) -> None:
        self.autosave.write_text(self.project.to_json(), encoding="utf-8")
        self._fill_heroes()
        self._draw_slots()
        self._update_counts()

    def _update_counts(self) -> None:
        n, h = self.project.count(), len(self.project.heroes)
        self.count_label.configure(
            text=f"{n} picture{'s' if n != 1 else ''} changed across {h} hero{'es' if h != 1 else ''}" if n
            else "No pictures changed yet"
        )
        installed = game.installed_vpk(self.paths) if self.paths else None
        state = "normal" if (n and self.catalog and not self._busy) else "disabled"
        self.export_btn.configure(state=state)
        self.install_btn.configure(state=state)
        self.uninstall_btn.configure(state="normal" if installed and not self._busy else "disabled")
        if installed and not self._busy:
            self.status.configure(text=f"Currently installed: {installed.name}")

    def _load_autosave(self) -> None:
        try:
            self.project = Project.from_json(self.autosave.read_text(encoding="utf-8"))
        except (OSError, ValueError, KeyError):
            self.project = Project()

    def _start_over(self) -> None:
        if self.project.count() and not messagebox.askyesno("Start over", "Clear every picture you've chosen?"):
            return
        self.project = Project()
        self.on_project_changed()

    # ---- project files ----
    def _save_bundle(self) -> None:
        f = filedialog.asksaveasfilename(title="Save project", defaultextension=".dlportraits",
                                         filetypes=BUNDLE_TYPES, initialfile="my-portraits.dlportraits")
        if f:
            self.project.save_bundle(Path(f))
            self.status.configure(text=f"Saved {f}")

    def _open_bundle(self) -> None:
        f = filedialog.askopenfilename(title="Open project", filetypes=BUNDLE_TYPES)
        if not f:
            return
        try:
            self.project = Project.load_bundle(Path(f), app_dir() / "images")
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Can't open project", str(e))
            return
        self.on_project_changed()

    # ---- export / install ----
    def _run(self, label: str, work, done) -> None:
        self._busy = True
        self._update_counts()
        self.status.configure(text=label)

        def worker():
            try:
                result = work(lambda m: self.root.after(0, lambda: self.status.configure(text=f"{label} {m}")))
                self.root.after(0, lambda: finish(result, None))
            except Exception as e:  # noqa: BLE001
                tb = traceback.format_exc()
                self.root.after(0, lambda: finish(None, (e, tb)))

        def finish(result, err):
            self._busy = False
            self._update_counts()
            if err:
                self.status.configure(text="Failed.")
                messagebox.showerror("Something went wrong", f"{err[0]}\n\n{err[1][-1500:]}")
            else:
                done(result)

        threading.Thread(target=worker, daemon=True).start()

    def _export(self) -> None:
        f = filedialog.asksaveasfilename(
            title="Export VPK", defaultextension=".vpk", initialfile="pak01_dir.vpk",
            filetypes=[("VPK", "*.vpk")],
        )
        if not f:
            return

        def done(res):
            out, warnings = res
            msg = (f"Saved {out}\n({out.stat().st_size / 1e6:.1f} MB)\n\nTo use it, put it in\n"
                   "Deadlock/game/citadel/addons/\nnamed pakXX_dir.vpk (pick a number no other mod uses).")
            if warnings:
                msg += "\n\nNotes:\n" + "\n".join(warnings)
            self.status.configure(text=f"Exported {out}")
            messagebox.showinfo("Exported", msg)

        self._run("Building...", lambda prog: build_vpk(self.project, self.catalog, Path(f), prog), done)

    def _install(self) -> None:
        def work(prog):
            tmp = Path(tempfile.mkdtemp()) / "pak_dir.vpk"
            try:
                out, warnings = build_vpk(self.project, self.catalog, tmp, prog)
                prog("Copying into Deadlock")
                return game.install(self.paths, out), warnings
            finally:
                shutil.rmtree(tmp.parent, ignore_errors=True)

        def done(res):
            dest, warnings = res
            msg = (f"Installed as {dest.name} in your Deadlock addons folder.\n\n"
                   "If Deadlock is open, restart it to see the new portraits.")
            if warnings:
                msg += "\n\nNotes:\n" + "\n".join(warnings)
            self.status.configure(text=f"Installed {dest}")
            messagebox.showinfo("Installed", msg)

        self._run("Installing...", work, done)

    def _uninstall(self) -> None:
        f = game.installed_vpk(self.paths) if self.paths else None
        if not f or not messagebox.askyesno("Uninstall", f"Remove {f.name} from Deadlock's addons folder?\n\n"
                                                         "Your chosen pictures stay in this app."):
            return
        game.uninstall(self.paths)
        self.status.configure(text=f"Removed {f.name}. Restart Deadlock to see the normal portraits.")
        self._update_counts()

    def _help(self) -> None:
        messagebox.showinfo(
            "How it works",
            "1. Pick a hero on the left.\n"
            "2. Click any portrait and choose your own picture. Use Adjust to move or zoom it.\n"
            "3. Click 'Install into Deadlock', then restart the game.\n\n"
            "Your picture is resized to exactly what the game uses, so any size works. "
            "PNGs with transparency keep their transparency.\n\n"
            "The mod only changes pictures, so it is safe to use in online matches. "
            "Everyone else still sees the normal portraits; only you see yours.\n\n"
            "To remove it, click Uninstall (or delete the pakXX_dir.vpk it made in game/citadel/addons).",
        )


def main() -> int:
    if os.environ.get("PORTRAIT_TOOL_SELFTEST"):
        from .selftest import run

        return run(os.environ["PORTRAIT_TOOL_SELFTEST"])
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:  # noqa: BLE001
            pass
    root = tk.Tk()
    App(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
