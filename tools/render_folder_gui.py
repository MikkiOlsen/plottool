"""A small window for render_folder.py: pick the folders, tick the figures, press Render.

uv run python tools/render_folder_gui.py
"""

import json
import queue
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from render_folder import render_file, workbooks

from plottool import report
from plottool.figures import catalog

FORMATS = ["svg", "png", "pdf"]
SETTINGS = Path.home() / ".plottool_render_folder.json"  # last folders and ticks, so the next run starts there


def load_settings() -> dict:
    try:
        return json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("plottool: render folder")
        self.geometry("1040x760")
        self.minsize(560, 480)
        saved = load_settings()
        self.messages = queue.Queue()  # worker thread -> log, read in poll()
        self.worker = None

        self.folder = tk.StringVar(value=saved.get("folder", ""))
        self.out = tk.StringVar(value=saved.get("out", ""))
        self.formats = {f: tk.BooleanVar(value=f in saved.get("formats", ["svg", "png"])) for f in FORMATS}
        self.tables = tk.BooleanVar(value=saved.get("tables", False))
        ticked = set(saved.get("figures", [f.id for f in catalog.FIGURES]))
        self.figures = {f.id: tk.BooleanVar(value=f.id in ticked) for f in catalog.FIGURES}

        main = ttk.Frame(self, padding=10)
        main.pack(fill="both", expand=True)
        main.columnconfigure(1, weight=1)
        for row, (label, var) in enumerate([("Excel folder", self.folder), ("Output folder", self.out)]):
            ttk.Label(main, text=label).grid(row=row, column=0, sticky="w", pady=2)
            ttk.Entry(main, textvariable=var).grid(row=row, column=1, sticky="ew", padx=5)
            ttk.Button(main, text="Browse...", command=lambda v=var: self.browse(v)).grid(row=row, column=2)

        options = ttk.Frame(main)
        options.grid(row=2, column=0, columnspan=3, sticky="w", pady=(8, 4))
        ttk.Label(options, text="Formats:").pack(side="left")
        for f, var in self.formats.items():
            ttk.Checkbutton(options, text=f, variable=var).pack(side="left", padx=4)
        ttk.Checkbutton(options, text="Also write tables.xlsx", variable=self.tables).pack(side="left", padx=(16, 0))

        figures = ttk.LabelFrame(main, text="Figures", padding=5)
        figures.grid(row=3, column=0, columnspan=3, sticky="nsew", pady=4)
        main.rowconfigure(3, weight=3)
        self.figure_list(figures)

        buttons = ttk.Frame(main)
        buttons.grid(row=4, column=0, columnspan=3, sticky="ew", pady=4)
        self.run_button = ttk.Button(buttons, text="Render", command=self.run)
        self.run_button.pack(side="right")
        self.progress = ttk.Progressbar(buttons, mode="determinate")
        self.progress.pack(side="left", fill="x", expand=True, padx=(0, 10))

        self.log = tk.Text(main, height=7, state="disabled", wrap="none")
        self.log.grid(row=5, column=0, columnspan=3, sticky="nsew")
        main.rowconfigure(5, weight=0)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.after(100, self.poll)

    def figure_list(self, parent):
        """The catalog's figures as checkboxes, a column per section, scrolling if the window is small."""
        top = ttk.Frame(parent)
        top.pack(fill="x")
        ttk.Button(top, text="All", command=lambda: self.tick(catalog.BY_ID, True)).pack(side="left")
        ttk.Button(top, text="None", command=lambda: self.tick(catalog.BY_ID, False)).pack(side="left", padx=4)

        canvas = tk.Canvas(parent, highlightthickness=0)
        scroll = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
        inner = ttk.Frame(canvas)
        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=scroll.set)
        canvas.bind_all("<MouseWheel>", lambda e: canvas.yview_scroll(-e.delta // 120, "units"))
        scroll.pack(side="right", fill="y")
        canvas.pack(fill="both", expand=True, pady=(5, 0))

        for col, section in enumerate(catalog.SECTIONS):
            ids = [f.id for f in catalog.FIGURES if f.section == section]
            box = ttk.Frame(inner, padding=(0, 0, 15, 0))
            box.grid(row=0, column=col, sticky="n")
            head = ttk.Frame(box)
            head.pack(anchor="w", pady=(0, 2))
            ttk.Label(head, text=section, font=("TkDefaultFont", 10, "bold")).pack(side="left")
            ttk.Button(head, text="all", width=4, command=lambda i=ids: self.tick(i, True)).pack(side="left", padx=4)
            ttk.Button(head, text="none", width=5, command=lambda i=ids: self.tick(i, False)).pack(side="left")
            for fid in ids:
                ttk.Checkbutton(box, text=catalog.BY_ID[fid].title, variable=self.figures[fid]).pack(anchor="w")

    def tick(self, ids, value: bool):
        for fid in ids:
            self.figures[fid].set(value)

    def browse(self, var: tk.StringVar):
        path = filedialog.askdirectory(initialdir=var.get() or None)
        if path:
            var.set(str(Path(path)))

    def write(self, text: str):
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def run(self):
        folder, out = Path(self.folder.get().strip()), Path(self.out.get().strip())
        formats = tuple(f for f, var in self.formats.items() if var.get())
        figure_ids = [fid for fid, var in self.figures.items() if var.get()]
        if not self.folder.get().strip() or not folder.is_dir():
            return messagebox.showerror("plottool", "Choose an Excel folder that exists.")
        if not self.out.get().strip():
            return messagebox.showerror("plottool", "Choose an output folder.")
        if not formats:
            return messagebox.showerror("plottool", "Tick at least one format.")
        if not figure_ids and not self.tables.get():
            return messagebox.showerror("plottool", "Tick at least one figure.")
        try:
            SETTINGS.write_text(
                json.dumps(
                    {
                        "folder": str(folder),
                        "out": str(out),
                        "formats": list(formats),
                        "tables": self.tables.get(),
                        "figures": figure_ids,
                    }
                ),
                encoding="utf-8",
            )
        except OSError:
            pass
        self.run_button.configure(state="disabled")
        self.worker = threading.Thread(
            target=self.render, args=(folder, out, formats, figure_ids, self.tables.get()), daemon=True
        )
        self.worker.start()

    def render(self, folder: Path, out: Path, formats, figure_ids, tables: bool):
        """In a worker thread, so the window stays responsive; talks to it through self.messages."""
        say = self.messages.put
        paths = workbooks(folder, out)
        say(("start", len(paths)))
        say(("log", f"Found {len(paths)} workbooks in {folder}"))
        done = failed = skipped = 0
        pool = report.process_pool(2)
        try:
            for i, path in enumerate(paths, 1):
                rel = path.relative_to(folder)
                dest = out / rel.parent / path.stem
                start = time.perf_counter()
                try:
                    n = render_file(path, dest, formats, pool, tables=tables, figure_ids=figure_ids)
                except Exception as e:  # not an export workbook, unreadable, ...: report it and go on
                    failed += 1
                    say(("log", f"[{i}/{len(paths)}] {rel}: FAILED ({type(e).__name__}: {e})"))
                else:
                    if n is None:
                        skipped += 1
                        say(("log", f"[{i}/{len(paths)}] {rel}: skipped, no AGS group sheets"))
                    else:
                        done += 1
                        say(("log", f"[{i}/{len(paths)}] {rel}: {n} figures ({time.perf_counter() - start:.1f} s)"))
                say(("progress", i))
        finally:
            pool.shutdown()
        say(("log", f"Done: {done} rendered, {skipped} skipped, {failed} failed -> {out}"))
        say(("end", None))

    def poll(self):
        while not self.messages.empty():
            kind, value = self.messages.get()
            if kind == "start":
                self.progress.configure(maximum=max(value, 1), value=0)
            elif kind == "progress":
                self.progress.configure(value=value)
            elif kind == "log":
                self.write(value)
            elif kind == "end":
                self.run_button.configure(state="normal")
        self.after(100, self.poll)

    def close(self):
        if (
            self.worker
            and self.worker.is_alive()
            and not messagebox.askyesno("plottool", "Still rendering. Close anyway?")
        ):
            return
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
