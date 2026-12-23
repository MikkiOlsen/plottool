"""A small window for figure_counts.py: pick the export, untick geology codes and boreholes to leave
out, tick the projects and figures, set a figure's own axis limits if wanted (Axis limits, as in the web
app), press Check to see the summary. Save to Excel writes the summary, the
projects and one sheet of rows per figure to an .xlsx. The export doesn't link rows to projects, so the
project ticks are only recorded.

    uv run python tools/figure_counts_gui.py
"""

import json
import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import polars as pl
from figure_counts import SUPPORTED, counts, geology_codes, highlights, issue_columns, load

from plottool import report
from plottool.figures import catalog
from plottool.figures.excel import chart_format, with_axes
from plottool.figures.styles import SOIL_TYPES, soil_types
from plottool.tables.export import to_xlsx

SETTINGS = Path.home() / ".plottool_figure_counts.json"  # last paths, ticks and exclusions


class CheckList(ttk.LabelFrame):
    """Scrolling checkboxes with All / None; ticked = included."""

    def __init__(self, parent, title: str, on_change=lambda: None):
        super().__init__(parent, text=title, padding=5)
        self.on_change = on_change
        top = ttk.Frame(self)
        top.pack(fill="x")
        ttk.Button(top, text="All", width=5, command=lambda: self.tick_all(True)).pack(side="left")
        ttk.Button(top, text="None", width=5, command=lambda: self.tick_all(False)).pack(side="left", padx=4)
        self.count = ttk.Label(top)
        self.count.pack(side="left", padx=4)
        self.presets = ttk.Frame(self)
        self.presets.pack(fill="x")

        canvas = tk.Canvas(self, highlightthickness=0, width=180)
        scroll = ttk.Scrollbar(self, orient="vertical", command=canvas.yview)
        self.inner = ttk.Frame(canvas)
        self.inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=self.inner, anchor="nw")
        canvas.configure(yscrollcommand=scroll.set)
        wheel = lambda e: canvas.yview_scroll(-e.delta // 120, "units")  # noqa: E731
        canvas.bind("<Enter>", lambda e: canvas.bind_all("<MouseWheel>", wheel))
        canvas.bind("<Leave>", lambda e: canvas.unbind_all("<MouseWheel>"))
        scroll.pack(side="right", fill="y")
        canvas.pack(fill="both", expand=True, pady=(5, 0))
        self.vars: dict = {}  # item -> BooleanVar

    def set_items(self, items: dict, excluded: set[str], sections: dict | None = None):
        """items: value -> label. A value is unticked when its str is in excluded. sections: value ->
        section name, shown as a heading with a separator above each new section's items."""
        for child in self.inner.winfo_children():
            child.destroy()
        self.vars = {}
        section = None
        for value, label in items.items():
            if sections and sections[value] != section:
                section = sections[value]
                if self.vars:
                    ttk.Separator(self.inner).pack(fill="x", pady=(6, 2))
                ttk.Label(self.inner, text=section, font="TkDefaultFont 9 bold").pack(anchor="w")
            var = tk.BooleanVar(value=str(value) not in excluded)
            var.trace_add("write", lambda *_: (self.show_count(), self.on_change()))
            ttk.Checkbutton(self.inner, text=label, variable=var).pack(anchor="w")
            self.vars[value] = var
        self.show_count()

    def set_presets(self, presets: dict[str, set]):
        """Buttons that tick exactly a preset's values and untick the rest. presets: label -> values."""
        for child in self.presets.winfo_children():
            child.destroy()
        for i, (label, values) in enumerate(presets.items()):
            button = ttk.Button(self.presets, text=label, command=lambda v=values: self.tick_only(v))
            button.grid(row=i // 2, column=i % 2, sticky="ew", padx=(0, 4), pady=(4, 0))

    def tick_all(self, value: bool):
        for var in self.vars.values():
            var.set(value)

    def tick_only(self, values: set):
        for value, var in self.vars.items():
            var.set(value in values)

    def ticked(self) -> list:
        return [v for v, var in self.vars.items() if var.get()]

    def unticked(self) -> list:
        return [v for v, var in self.vars.items() if not var.get()]

    def show_count(self):
        self.count.configure(text=f"{len(self.ticked())} of {len(self.vars)}")


class AxesPanel(ttk.LabelFrame):
    """The user's own axis limits per figure, as the web app's axes form (figures.excel.with_axes): an
    empty field keeps the legacy limit, "auto" lets the data decide."""

    def __init__(self, parent, axes: dict, on_change=lambda: None):
        super().__init__(parent, text="Axis limits (empty = as the legacy chart, auto = from the data)", padding=5)
        self.axes = axes  # figure id -> {"x_axis": {"min", "max", "log"}, "y_axis": {...}}, only what was set
        self.on_change = on_change
        self.figure = tk.StringVar(value=SUPPORTED[0].id)
        box = ttk.Combobox(self, textvariable=self.figure, values=[s.id for s in SUPPORTED], state="readonly", width=18)
        box.grid(row=0, column=0, rowspan=2, padx=(0, 10))
        box.bind("<<ComboboxSelected>>", lambda e: self.show())
        self.fields, self.legacy = {}, {}
        for r, key in enumerate(("x_axis", "y_axis")):
            ttk.Label(self, text=f"{key[0]} min").grid(row=r, column=1, sticky="e")
            lo, hi, log = ttk.Entry(self, width=10), ttk.Entry(self, width=10), tk.BooleanVar()
            lo.grid(row=r, column=2, padx=2, pady=1)
            ttk.Label(self, text="max").grid(row=r, column=3)
            hi.grid(row=r, column=4, padx=2)
            ttk.Checkbutton(self, text="log", variable=log).grid(row=r, column=5, padx=4)
            self.legacy[key] = ttk.Label(self, foreground="gray")
            self.legacy[key].grid(row=r, column=6, sticky="w")
            self.fields[key] = (lo, hi, log)
        ttk.Button(self, text="Apply", command=self.apply).grid(row=0, column=7, padx=(10, 0))
        ttk.Button(self, text="Legacy axes", command=self.reset).grid(row=1, column=7, padx=(10, 0))
        self.own = ttk.Label(self, foreground="gray")
        self.own.grid(row=2, column=0, columnspan=8, sticky="w", pady=(4, 0))
        self.show()

    def legacy_format(self) -> dict:
        return chart_format(catalog.BY_ID[self.figure.get()].legacy)

    def show(self):
        """The fields of the chosen figure: its own settings, the legacy ones in gray beside them."""
        fmt, mine = self.legacy_format(), self.axes.get(self.figure.get(), {})
        for key, (lo, hi, log) in self.fields.items():
            legacy, axis = fmt[key], mine.get(key, {})
            for entry, limit in ((lo, "min"), (hi, "max")):
                entry.delete(0, "end")
                entry.insert(0, str(axis.get(limit, "")))
            log.set(axis.get("log", bool(legacy.get("log"))))
            shown = [f"{legacy[k]:g}" if legacy.get(k) is not None else "auto" for k in ("min", "max")]
            self.legacy[key].configure(text=f"legacy: {shown[0]} to {shown[1]}{', log' if legacy.get('log') else ''}")
        self.own.configure(text="Own axes: " + (", ".join(sorted(self.axes)) or "none"))

    def apply(self):
        fmt, settings = self.legacy_format(), {}
        for key, (lo, hi, log) in self.fields.items():
            axis = {}
            for entry, limit in ((lo, "min"), (hi, "max")):
                text = entry.get().strip()
                if text:
                    try:
                        axis[limit] = "auto" if text.lower() == "auto" else float(text.replace(",", "."))
                    except ValueError:
                        return messagebox.showerror("plottool", f"{key[0]} {limit}: {text!r} is not a number or auto.")
            if log.get() != bool(fmt[key].get("log")):
                axis["log"] = log.get()
            if axis:
                settings[key] = axis
        try:
            with_axes(fmt, settings)  # the settings can be drawn
        except ValueError as e:
            return messagebox.showerror("plottool", str(e))
        self.set(settings)

    def reset(self):
        self.set({})

    def set(self, settings: dict):
        if settings:
            self.axes[self.figure.get()] = settings
        else:
            self.axes.pop(self.figure.get(), None)
        self.show()
        self.on_change()


class App(tk.Tk):
    def __init__(self, settings: Path = SETTINGS):
        super().__init__()
        self.title("plottool: figure counts")
        self.geometry("1100x800")
        self.minsize(640, 520)
        self.settings = settings
        try:
            saved = json.loads(settings.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        self.messages = queue.Queue()  # worker thread -> window, read in poll()
        self.worker = None
        self.raw = self.raw_path = self.projects = None  # the loaded export, reused until the path changes
        self.result = None  # (summary, projects, sheets) of the last Check, until a tick or the export changes
        self.tick_changes = self.checked_ticks = 0  # a Check's result is only kept if no tick changed meanwhile
        self.out = saved.get("out", "")  # the last saved .xlsx
        self.saved_excluded = {
            "geology": set(saved.get("excluded_geology", [])),
            "boreholes": set(saved.get("excluded_boreholes", [])),
            "projects": set(saved.get("excluded_projects", [])),
        }

        self.export = tk.StringVar(value=saved.get("export", ""))
        self.status = tk.StringVar(value="Choose an export workbook and press Load.")

        main = ttk.Frame(self, padding=10)
        main.pack(fill="both", expand=True)
        main.columnconfigure(1, weight=1)
        ttk.Label(main, text="Export (.xlsx)").grid(row=0, column=0, sticky="w", pady=2)
        entry = ttk.Entry(main, textvariable=self.export)
        entry.grid(row=0, column=1, sticky="ew", padx=5)
        entry.bind("<Return>", lambda e: self.load())
        ttk.Button(main, text="Browse...", command=self.browse_export).grid(row=0, column=2)
        self.load_button = ttk.Button(main, text="Load", command=self.load)
        self.load_button.grid(row=0, column=3, padx=(5, 0))

        self.axes = AxesPanel(main, saved.get("axes", {}), self.stale)
        self.axes.grid(row=1, column=0, columnspan=4, sticky="ew", pady=(6, 0))

        lists = ttk.Frame(main)
        lists.grid(row=2, column=0, columnspan=4, sticky="nsew", pady=6)
        main.rowconfigure(2, weight=1)
        lists.rowconfigure(0, weight=1)
        lists.rowconfigure(2, weight=3)
        for col, weight in enumerate((1, 1, 3)):
            lists.columnconfigure(col, weight=weight, uniform="lists")
        self.projects_box = CheckList(lists, "Projects", self.stale)
        self.geology = CheckList(lists, "Geology codes (ticked = included)", self.stale)
        self.boreholes = CheckList(lists, "Boreholes (ticked = included)", self.stale)
        self.figures = CheckList(lists, "Figures", self.stale)
        self.projects_box.grid(row=0, column=0, sticky="nsew")
        ttk.Label(
            lists,
            text="The export doesn't link rows to projects: all rows are used.",
            foreground="gray",
            wraplength=200,
        ).grid(row=1, column=0, sticky="w", pady=(2, 4))
        self.geology.grid(row=2, column=0, sticky="nsew")
        for col, box in ((1, self.boreholes), (2, self.figures)):
            box.grid(row=0, column=col, rowspan=3, sticky="nsew", padx=(5, 0))
        ticked = set(saved.get("figures", [s.id for s in SUPPORTED]))
        self.figures.set_items(
            {s.id: f"{s.id}  {s.title}" for s in SUPPORTED},
            {s.id for s in SUPPORTED} - ticked,
            {s.id: s.section for s in SUPPORTED},
        )

        buttons = ttk.Frame(main)
        buttons.grid(row=3, column=0, columnspan=4, sticky="ew", pady=4)
        self.check_button = ttk.Button(buttons, text="Check", command=self.check)
        self.check_button.pack(side="left")
        self.save_button = ttk.Button(buttons, text="Save to Excel...", command=self.save, state="disabled")
        self.save_button.pack(side="left", padx=(5, 0))
        self.open_button = ttk.Button(buttons, text="Open Excel file", command=self.open_out, state="disabled")
        self.open_button.pack(side="left", padx=5)
        ttk.Label(buttons, textvariable=self.status).pack(side="left", padx=10)

        table = ttk.Frame(main)
        table.grid(row=4, column=0, columnspan=4, sticky="nsew")
        main.rowconfigure(4, weight=1)
        self.tree = ttk.Treeview(table, show="headings")
        ys = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        xs = ttk.Scrollbar(table, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        self.tree.tag_configure("issue", background="#FFE699")  # rows hidden by NA, missing values, ...
        ys.pack(side="right", fill="y")
        xs.pack(side="bottom", fill="x")
        self.tree.pack(fill="both", expand=True)

        self.protocol("WM_DELETE_WINDOW", self.close)
        self.poll_id = self.after(100, self.poll)
        if self.export.get() and Path(self.export.get()).is_file():
            self.load()

    def browse_export(self):
        current = Path(self.export.get())
        path = filedialog.askopenfilename(
            initialdir=current.parent if self.export.get() else None,
            filetypes=[("Excel workbook", "*.xlsx"), ("All files", "*.*")],
        )
        if path:
            self.export.set(str(Path(path)))
            self.load()

    def default_out(self) -> str:
        export = Path(self.export.get().strip())
        return str(export.with_name(f"{export.stem}_check.xlsx")) if self.export.get().strip() else ""

    def busy(self, text: str) -> bool:
        if self.worker and self.worker.is_alive():
            return True
        self.status.set(text)
        for button in (self.load_button, self.check_button, self.save_button):
            button.configure(state="disabled")
        return False

    def start(self, target, *args):
        self.worker = threading.Thread(target=self.run_job, args=(target, *args), daemon=True)
        self.worker.start()

    def run_job(self, target, *args):
        """In a worker thread, so the window stays responsive; talks to it through self.messages."""
        try:
            self.messages.put(target(*args))
        except PermissionError as e:
            self.messages.put(("error", f"Can't write {e.filename}: close the file in Excel and save again."))
        except Exception as e:  # unreadable workbook, not an export, ...: report it, keep the window
            self.messages.put(("error", f"{type(e).__name__}: {e}"))

    def load(self):
        path = Path(self.export.get().strip())
        if not self.export.get().strip() or not path.is_file():
            return self.error("Choose an export workbook that exists.")
        if self.busy(f"Loading {path.name}..."):
            return
        self.result = None
        self.start(read_export, path)

    def check(self):
        figure_ids = self.figures.ticked()
        if self.raw is None or self.raw_path != Path(self.export.get().strip()):
            return self.error("Load the export first.")
        if not self.projects_box.ticked():
            return self.error("Tick at least one project.")
        if not figure_ids:
            return self.error("Tick at least one figure.")
        # nothing unticked: no filter at all, as the command line without --exclude-...
        exclude_geology, exclude_boreholes = self.geology.unticked(), self.boreholes.unticked()
        self.save_settings()
        if self.busy("Checking..."):
            return
        projects = self.projects.with_columns(
            selected=pl.col("PROJ_ID").is_in(self.projects_box.ticked()).replace_strict({True: "yes", False: "no"})
        )
        self.checked_ticks = self.tick_changes
        axes = {f: a for f, a in self.axes.axes.items() if f in figure_ids}
        self.start(check_export, self.raw, projects, figure_ids, exclude_geology, exclude_boreholes, axes)

    def stale(self):
        """A tick changed: the last Check (or the one running) no longer matches the window."""
        self.tick_changes += 1
        self.result = None
        self.save_button.configure(state="disabled")

    def save(self):
        if self.result is None:
            return self.error("Press Check first.")
        current = Path(self.out or self.default_out())
        path = filedialog.asksaveasfilename(
            initialdir=current.parent,
            initialfile=current.name,
            defaultextension=".xlsx",
            filetypes=[("Excel workbook", "*.xlsx")],
        )
        if not path:  # cancelled
            return
        out = Path(path)
        if out.suffix.lower() != ".xlsx":
            return self.error("Choose an output .xlsx file.")
        if not out.parent.is_dir():
            return self.error(f"The output folder {out.parent} does not exist.")
        self.out = str(out)
        self.save_settings()
        if self.busy(f"Writing {out.name}..."):
            return
        self.start(write_result, self.result, out)

    def poll(self):
        while not self.messages.empty():
            kind, value = self.messages.get()
            if kind == "loaded":
                self.loaded(*value)
            elif kind == "checked":
                self.checked(*value)
            elif kind == "saved":
                self.saved(value)
            elif kind == "error":
                self.error(value)
            self.load_button.configure(state="normal")
            self.check_button.configure(state="normal")
            self.save_button.configure(state="normal" if self.result else "disabled")
        self.poll_id = self.after(100, self.poll)

    def loaded(self, path: Path, raw, projects: pl.DataFrame, codes: list, boreholes: list):
        self.save_settings()  # the exclusions on screen carry over to the new export
        self.raw, self.raw_path, self.projects, self.result = raw, path, projects, None
        self.projects_box.set_items({p: f"{p}  {name}" for p, name in projects.rows()}, self.saved_excluded["projects"])
        self.geology.set_items({c: str(c) for c in codes}, self.saved_excluded["geology"])
        # the web app's geology presets (styles.SOIL_TYPES), offered when a code is in them
        types = {c: soil_types(str(c)) for c in codes}
        presets = {label: {c for c, ts in types.items() if t in ts} for t, (label, _) in SOIL_TYPES.items()}
        self.geology.set_presets({label: members for label, members in presets.items() if members})
        self.boreholes.set_items({b: str(b) for b in boreholes}, self.saved_excluded["boreholes"])
        n = projects.height
        self.status.set(
            f"Loaded {path.name}: {n} project{'s' * (n != 1)}, {len(codes)} geology codes, {len(boreholes)} boreholes."
        )

    def checked(self, table: pl.DataFrame, projects: pl.DataFrame, sheets: dict):
        self.tree.delete(*self.tree.get_children())
        self.tree.configure(columns=table.columns)
        for c in table.columns:
            wide = c in ("figure", "entry")
            self.tree.heading(c, text=c)
            self.tree.column(c, width=220 if wide else 90, anchor="w" if wide else "e", stretch=False)
        flags = highlights(table, {})["Summary"]
        for row, flag in zip(table.rows(), flags, strict=True):
            self.tree.insert(
                "",
                "end",
                values=["" if v is None else v for v in row],  # curves: PSD only
                tags=("issue",) if flag else (),
            )
        totals = table.filter(pl.col("entry") == "TOTAL")
        hidden = sum(totals[c].sum() for c in issue_columns(table))
        self.status.set(
            f"Checked {len(sheets)} figure{'s' * (len(sheets) != 1)}: {totals['shown'].sum()} points "
            f"shown"
            + (f", {hidden} not shown because of NA, missing values or the axes (highlighted)." if hidden else ".")
        )
        if self.tick_changes != self.checked_ticks:
            self.status.set("The ticks changed during Check: press Check again.")
            return
        self.result = (table, projects, sheets)

    def saved(self, out: Path):
        self.last_out = out
        self.open_button.configure(state="normal")
        self.status.set(f"Wrote {out}")

    def error(self, text: str):
        self.status.set(text)
        messagebox.showerror("plottool", text)

    def open_out(self):
        try:
            os.startfile(self.last_out)
        except OSError as e:
            self.error(f"Can't open {self.last_out}: {e}")

    def save_settings(self):
        for name, box in (("geology", self.geology), ("boreholes", self.boreholes), ("projects", self.projects_box)):
            if box.vars:  # before the first load, keep the saved exclusions
                self.saved_excluded[name] = {str(v) for v in box.unticked()}
        try:
            self.settings.write_text(
                json.dumps(
                    {
                        "export": self.export.get().strip(),
                        "out": self.out,
                        "figures": self.figures.ticked(),
                        "axes": self.axes.axes,
                        "excluded_geology": sorted(self.saved_excluded["geology"]),
                        "excluded_boreholes": sorted(self.saved_excluded["boreholes"]),
                        "excluded_projects": sorted(self.saved_excluded["projects"]),
                    },
                    indent=1,
                ),
                encoding="utf-8",
            )
        except OSError:
            pass

    def close(self):
        self.save_settings()
        self.destroy()

    def destroy(self):
        self.after_cancel(self.poll_id)
        super().destroy()


def read_export(path: Path):
    raw, projects = load(path)
    codes = sorted(geology_codes(raw, report.calculate(raw)), key=str)
    boreholes = sorted(set(raw["LOCA"]["LOCA_ID"].drop_nulls().to_list()), key=str)
    return "loaded", (path, raw, projects, codes, boreholes)


def check_export(raw, projects: pl.DataFrame, figure_ids, exclude_geology, exclude_boreholes, axes):
    """projects: PROJ_ID, PROJ_NAME, selected (yes/no), kept to be saved as its own sheet."""
    table, sheets = counts(raw, figure_ids, exclude_geology, exclude_boreholes, axes)
    return "checked", (table, projects, sheets)


def write_result(result, out: Path):
    """The summary, the projects, then one sheet of rows per figure."""
    table, projects, sheets = result
    try:
        out.write_bytes(
            to_xlsx([("Summary", table), ("Projects", projects), *sheets.items()], highlight=highlights(table, sheets))
        )
    except PermissionError as e:  # name the file also when the open succeeded and the write failed
        raise PermissionError(e.errno, e.strerror, str(out)) from e
    return "saved", out


if __name__ == "__main__":
    App().mainloop()
