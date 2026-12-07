"""Compare the legacy Excel tool's output (from tools/legacy_run.py) with this tool, on the same
AGS export. Prints a report and exits non-zero if anything differs.

    uv run python tools/legacy_compare.py data/demo-export.xlsx out/legacy

Figures: every series of every legacy chart against the matching figure (FigureSpec.legacy):
name, order, every point, marker, size, fill and edge colour (PSD: line colour, weight, dash).
Tables: every legacy pivot against the matching table, cell by cell.
"""

import json
import math
import sys
from collections import Counter
from pathlib import Path

import matplotlib
import polars as pl

matplotlib.use("Agg")

from plottool import report  # noqa: E402
from plottool.data.db import connection  # noqa: E402
from plottool.figures import catalog  # noqa: E402

EXCEL_MARKERS = {1: "s", 2: "D", 3: "^", 5: "*", 8: "o", 9: "+", -4168: "x", -4115: "_", -4118: "."}
# MsoLineDashStyle -> the dash pattern styles.json uses (in line widths)
EXCEL_DASH = {1: None, 2: (1, 1), 3: (0.001, 2), 4: (4, 3), 5: (4, 3, 1, 3), 6: (4, 3, 1, 3, 1, 3),
              7: (8, 3), 8: (8, 3, 1, 3), 9: (8, 3, 1, 3, 1, 3)}


def excel_colour(c) -> str | None:
    if not isinstance(c, (int, float)) or c < 0:
        return None
    c = int(c)
    return f"#{c & 0xFF:02X}{(c >> 8) & 0xFF:02X}{(c >> 16) & 0xFF:02X}"


def mpl_colour(c) -> str:
    return matplotlib.colors.to_hex(c).upper()


def num(v):
    return None if v is None or isinstance(v, str) else round(float(v), 9)


def points(xs, ys) -> Counter:
    xs = xs if isinstance(xs, list) else [xs]
    ys = ys if isinstance(ys, list) else [ys]
    return Counter((num(x), num(y)) for x, y in zip(xs, ys) if num(x) is not None and num(y) is not None)


class Report:
    def __init__(self):
        self.lines, self.failures = [], 0

    def ok(self, what: str):
        self.lines.append(f"  OK    {what}")

    def diff(self, what: str, detail: str = ""):
        self.failures += 1
        self.lines.append(f"  DIFF  {what}" + (f"\n          {detail}" if detail else ""))

    def note(self, what: str):
        self.lines.append(f"  NOTE  {what}")

    def head(self, what: str):
        self.lines.append(f"\n{what}")


def new_series(spec, data) -> list[dict]:
    """What the new tool draws, read back from the matplotlib figure."""
    job = report.figure_jobs(data, [spec.id])[0]
    fig = job.make(job.df, **job.kwargs)
    ax = fig.axes[0]
    out = []
    for line in ax.lines:
        if spec.kind == "grain_size":
            if line.get_zorder() != 3:
                continue  # fraction band ticks
        elif line.get_label().startswith("_") or line.get_label() in ("A-line", "U-line"):
            continue
        out.append({"name": line.get_label(), "x": list(line.get_xdata()), "y": list(line.get_ydata()),
                    "marker": line.get_marker(), "size": line.get_markersize(),
                    "fill": mpl_colour(line.get_markerfacecolor()), "edge": mpl_colour(line.get_markeredgecolor()),
                    "line_colour": mpl_colour(line.get_color()), "line_weight": line.get_linewidth(),
                    "dashes": tuple(line._unscaled_dash_pattern[1]) if line.get_linestyle() == "--" else None})
    return out


def compare_scatter(rep: Report, name: str, legacy: dict, new: list[dict]):
    old = [s for s in legacy["series"] if not s["name"].startswith(("Keep_", "Cloud_", "Background"))]
    old = [s for s in old if points(s["x"], s["y"])]  # a series with no plottable point draws nothing
    old_names = [s["name"] for s in sorted(old, key=lambda s: s["plot_order"])]
    new_names = [s["name"] for s in new]
    if old_names != new_names:
        rep.diff(f"{name}: series", f"legacy {old_names}\n          new    {new_names}")
        return
    bad = []
    for o, n in zip(sorted(old, key=lambda s: s["plot_order"]), new):
        po, pn = points(o["x"], o["y"]), points(n["x"], n["y"])
        if po != pn:
            bad.append(f"{o['name']}: points legacy-only {sorted((po - pn).elements())[:4]} "
                       f"new-only {sorted((pn - po).elements())[:4]}")
        look_o = (EXCEL_MARKERS.get(o["marker"], o["marker"]), float(o["size"]), excel_colour(o["fill"]),
                  excel_colour(o["edge"]))
        look_n = (n["marker"], float(n["size"]), n["fill"], n["edge"])
        if look_o != look_n:
            bad.append(f"{o['name']}: style legacy {look_o} new {look_n}")
    n_pts = sum(sum(points(s["x"], s["y"]).values()) for s in old)
    if bad:
        rep.diff(f"{name}: {len(old)} series", "\n          ".join(bad))
    else:
        rep.ok(f"{name}: {len(old)} series, {n_pts} points, same order, markers and colours")


def compare_psd(rep: Report, name: str, legacy: dict, new: list[dict]):
    old = [s for s in legacy["series"] if not s["name"].startswith(("Keep_", "Cloud_")) and points(s["x"], s["y"])]
    old_curves = Counter(frozenset(points(s["x"], s["y"]).items()) for s in old)
    new_curves = Counter(frozenset(points(s["x"], s["y"]).items()) for s in new)
    if old_curves != new_curves:
        missing = [dict(c) for c in old_curves - new_curves]
        rep.diff(f"{name}: curves", f"legacy {len(old)} curves, new {len(new)}; legacy curves not in new: "
                 + "; ".join(f"{len(c)} points" for c in missing))
    by_points = {frozenset(points(s["x"], s["y"]).items()): s for s in new}
    bad, matched = [], 0
    for o in old:
        n = by_points.get(frozenset(points(o["x"], o["y"]).items()))
        if n is None:
            continue
        matched += 1
        look_o = (excel_colour(o["line_colour"]), round(float(o["line_weight"]), 2), EXCEL_DASH.get(o["line_dash"], o["line_dash"]))
        look_n = (n["line_colour"], round(n["line_weight"], 2), n["dashes"])
        if look_o != look_n:
            bad.append(f"{o['name']}: legacy {look_o} new {look_n}")
    if bad:
        rep.diff(f"{name}: line styles", "\n          ".join(bad[:6]))
    else:
        rep.ok(f"{name}: {matched} matching curves have the same line colour, weight and dash")


def compare_figures(rep: Report, charts: dict, data: dict):
    rep.head("FIGURES")
    for spec in catalog.FIGURES:
        legacy = charts.get(spec.legacy)
        if legacy is None:
            rep.note(f"{spec.id}: no legacy chart named {spec.legacy!r}")
            continue
        if spec.kind in ("class_distribution", "class_vs_level"):
            continue  # compared with the tables (they are pivot charts in the legacy tool)
        new = new_series(spec, data)
        if spec.kind == "grain_size":
            compare_psd(rep, f"{spec.id} ({spec.legacy})", legacy, new)
        else:
            compare_scatter(rep, f"{spec.id} ({spec.legacy})", legacy, new)


# new table id -> legacy pivot (Tables_Soil / Tables_Rock)
STATS_PIVOTS = {
    "t_lnmc": "Tables_Soil!PivotTable1", "t_ivan": "Tables_Soil!PivotTable5",
    "t_ivan_lvl": "Tables_Soil!PivotTable2", "t_llpl": "Tables_Soil!PivotTable3",
    "t_ispt": "Tables_Soil!PivotTable6", "t_rwco": "Tables_Rock!PivotTable5",
    "t_rucs_mc": "Tables_Rock!PivotTable6", "t_iden": "Tables_Rock!pvtIDEN",
    "t_rden": "Tables_Rock!PivotTable7", "t_ucs_weth": "Tables_Rock!PivotTable3",
    "t_ucs_lvl": "Tables_Rock!PivotTable4", "t_rten": "Tables_Rock!PivotTable10",
    "t_e50_ep": "Tables_Rock!PivotTable8", "t_e50_sg": "Tables_Rock!PivotTable14",
    "t_rqd": "Tables_Rock!PivotTable9",
}
STAT_NAMES = {"No. Tests": "n", "Min": "min", "Max": "max", "Mean": "mean", "St. Dev": "sd",
              "xth percentile": "p_lo", "yth percentile": "p_mid", "zth percentile": "p_hi",
              "P5": "p_lo", "P40": "p_mid", "P95": "p_hi"}


def stat_name(header: str) -> str | None:
    h = str(header).split("[")[0].strip()
    return STAT_NAMES.get(h)


def norm_key(v) -> str:
    """Group labels: legacy '(blank)' is geology NA; level bands '06 to 04' == '6 to 4'."""
    if v is None:
        return ""
    s = str(v).replace("−", "-")
    if s == "(blank)":
        return "NA"
    if " to " in s:
        parts = s.split(" to ")
        try:
            return " to ".join(f"{float(p):g}" for p in parts)
        except ValueError:
            return " to ".join(f"{float(p):g}" if p.lstrip("-").isdigit() else p for p in parts)
    return s


def legacy_rows(values) -> tuple[list[str], list[tuple], list[dict]]:
    """Pivot -> (stat names, group keys in order, stat values); subtotal rows dropped."""
    header, rows = values[0], values[1:]
    stat_cols = {i: stat_name(h) for i, h in enumerate(header) if stat_name(h)}
    key_cols = [i for i, h in enumerate(header) if i not in stat_cols and h != "Index"]
    keys, stats, last = [], [], [None] * len(header)
    for r in rows:
        if any(isinstance(c, str) and (c.endswith(" Total") or c == "Grand Total") for c in r):
            continue
        r = [c if c is not None or i not in key_cols else last[i] for i, c in enumerate(r)]
        last = r
        keys.append(tuple(norm_key(r[i]) for i in key_cols))
        stats.append({name: r[i] for i, name in stat_cols.items()})
    return list(stat_cols.values()), keys, stats


def close(a, b) -> bool:
    if a is None or b is None or (isinstance(b, float) and math.isnan(b)):
        return (a is None or a == 0) and (b is None or (isinstance(b, float) and math.isnan(b)) or b == 0)
    return abs(float(a) - float(b)) <= 1e-9 * max(1.0, abs(float(a)))


def compare_stats(rep: Report, tid: str, pivot: dict, df: pl.DataFrame):
    values = pivot["values"]
    if not isinstance(values, list) or len(values) < 2:
        rep.diff(f"{tid}: legacy pivot is empty", f"new tool has {df.height} rows")
        return
    names, keys, stats = legacy_rows(values)
    new_stat_cols = {c: stat_name(c) for c in df.columns if stat_name(c)}
    key_cols = [c for c in df.columns if c not in new_stat_cols]
    new_keys = [tuple(norm_key(v) for v in row) for row in df.select(key_cols).rows()]
    new_stats = [{new_stat_cols[c]: v for c, v in row.items() if c in new_stat_cols}
                 for row in df.select(list(new_stat_cols)).to_dicts()]
    if set(keys) != set(new_keys):
        rep.diff(f"{tid}: groups", f"legacy-only {sorted(set(keys) - set(new_keys))} "
                 f"new-only {sorted(set(new_keys) - set(keys))}")
    by_key = dict(zip(new_keys, new_stats))
    bad = []
    for k, s in zip(keys, stats):
        if k not in by_key:
            continue
        for name in names:
            if not close(s[name], by_key[k].get(name)):
                bad.append(f"{k} {name}: legacy {s[name]} new {by_key[k].get(name)}")
    if bad:
        rep.diff(f"{tid}: values", "\n          ".join(bad[:8]))
    common = [k for k in keys if k in by_key]
    new_order = [k for k in new_keys if k in set(keys)]
    if common != new_order:
        rep.diff(f"{tid}: row order", f"legacy {common}\n          new    {new_order}")
    if not bad and set(keys) == set(new_keys) and common == new_order:
        rep.ok(f"{tid}: {len(keys)} rows x {len(names)} statistics, same values and order")


def pivot_matrix(pivot: dict, columns: dict[str, str], key_col: int | None = 0) -> dict:
    """Pivot -> {row key: {new column: value}}; columns maps legacy header -> new column."""
    values = pivot["values"]
    if not isinstance(values, list) or len(values) < 2:
        return {}
    header = [str(h) for h in values[0]]
    out = {}
    for r in values[1:]:
        key = "All" if key_col is None else norm_key(r[key_col])
        if key in ("", "Grand Total") or key.endswith(" Total"):
            continue
        out[key] = {new: r[header.index(old)] for old, new in columns.items() if old in header}
    return out


def compare_matrix(rep: Report, tid: str, legacy: dict, df: pl.DataFrame, key: str, skip_keys=("NA",)):
    if not legacy:
        rep.diff(f"{tid}: legacy pivot is empty", f"new tool has {df.height} rows")
        return
    new = {norm_key(r[key]): r for r in df.to_dicts()}
    lk = [k for k in legacy if k not in skip_keys]
    nk = [k for k in new if k not in skip_keys and k in legacy or k == "All" and "All" in legacy]
    if set(lk) - set(new):
        rep.diff(f"{tid}: rows", f"legacy-only {sorted(set(lk) - set(new))}")
    bad = [f"{k} {c}: legacy {v} new {new[k][c]}" for k in lk if k in new
           for c, v in legacy[k].items() if not close(v, new[k][c])]
    cols = sorted({c for row in legacy.values() for c in row})
    if bad:
        rep.diff(f"{tid}: values", "\n          ".join(bad[:8]))
    else:
        rep.ok(f"{tid}: {len(lk)} rows x {len(cols)} columns, same values" + (
            "" if [k for k in lk if k in new] == [k for k in nk if k in lk] else " (row order differs)"))


def compare_tables(rep: Report, pivots: dict, data, raw):
    rep.head("TABLES")
    results = {spec.id: df for spec, df in report.tables(data, raw)}
    for tid, pivot_name in STATS_PIVOTS.items():
        compare_stats(rep, f"{tid} ({pivot_name})", pivots[pivot_name], results[tid])

    # GRAG: the legacy pivot has a total row per fraction ("GRAG_CLAY") above its units
    grag = pivots["Tables_Soil!pvtGRAG_Full"]["values"]
    fractions = {"GRAG_CLAY": "Clay", "GRAG_FINE": "Fines", "GRAG_GRAV": "Gravel", "GRAG_SAND": "Sand",
                 "GRAG_SILT": "Silt"}
    if isinstance(grag, list) and len(grag) > 1:
        rows, frac = [grag[0][:1] + ["Fraction"] + grag[0][1:]], None
        for r in grag[1:]:
            if r[0] in fractions:
                frac = fractions[r[0]]
            else:
                rows.append([r[0], frac, *r[1:]])
        grag = [[rows[0][1], rows[0][0], *rows[0][2:]]] + [[r[1], r[0], *r[2:]] for r in rows[1:]]
    compare_stats(rep, "t_grag (pvtGRAG_Full)", {"values": grag}, results["t_grag"])
    compact = pivots["Tables_Soil!pvtGRAG_Compact"]["values"]
    if isinstance(compact, list) and len(compact) > 2:
        legacy = [(norm_key(r[1]), *r[2:]) for r in compact[2:]]  # two header rows, then Index, unit, cells
        new = [tuple(r) for r in results["t_grag_compact"].rows()]
        if legacy == new:
            rep.ok(f"t_grag_compact (pvtGRAG_Compact): {len(new)} rows x {len(new[0]) - 1} cells, same text and order")
        else:
            rep.diff("t_grag_compact (pvtGRAG_Compact)", f"legacy {legacy}\n          new    {new}")
    else:
        rep.diff("t_grag_compact (pvtGRAG_Compact): legacy pivot is empty")

    # points: the legacy macro labels LOCA_LOCY "East" and LOCA_LOCX "North" (swapped)
    points = pivot_matrix(pivots["Tables_Soil!pvtPointTable"], {
        "East [m UTM32]": "North", "North [m UTM32]": "East", "Ground level [m DVR90]": "Elevation",
        "Borehole Depth [m]": "Hole depth", "Depth top [m DVR90]": "Top (m)", "Depth base [m DVR90]": "Base (m)",
        "Thickness [m]": "Thickness (m)"})
    compare_matrix(rep, "t_points (pvtPointTable)", points, results["t_points"], "Point")
    rep.note("t_points: the legacy table also has Level top / Level base [m DVR90] columns")

    for tid, overall, per_unit, classes in [
            ("t_weth", "PivotTable1", "pivIndDist", ["H1", "H2", "H3", "H4", "H5"]),
            ("t_weth_cl", "PivotTable15", "PivotTable18", ["H0", "H1", "H2", "H3", "H4", "H5"]),
            ("t_frac", "PivotTable13", "PivotTable16", ["FI1", "FI2", "FI3", "FI4", "FI5"])]:
        names = {"H0": "Core Loss", "FI1": "FI [0,1]", "FI2": "FI ]1,2]", "FI3": "FI ]2,3]", "FI4": "FI ]3,4]",
                 "FI5": "FI ]4,5]"}
        cols = {names.get(c, c): f"{c} (%)" for c in classes}
        legacy = {**pivot_matrix(pivots[f"Tables_Rock!{overall}"], cols, key_col=None),
                  **pivot_matrix(pivots[f"Tables_Rock!{per_unit}"], cols)}
        if legacy and all(v is None for row in legacy.values() for v in row.values()):
            legacy = {}
        compare_matrix(rep, f"{tid} ({overall} + {per_unit})", legacy, results[tid], "Geology")

    averages = pivot_matrix(pivots["Tables_Rock!PivotTable2"], {
        "RTEN TENS UCSavg": "Tensile strength (MPa)", "RUCS UCS UCSavg": "UCS (MPa)",
        "RUCS YNG \nLarge Strain (Eavg)": "E50 end plates (MPa)",
        "RUCS YNG \nSmall Strain (Eavg)": "E50 strain gauges (MPa)"})
    compare_matrix(rep, "t_averages (PivotTable2)", averages, results["t_averages"], "Geology")


def main(export: Path, legacy_dir: Path) -> int:
    charts = json.loads((legacy_dir / "charts.json").read_text(encoding="utf-8"))
    pivots = json.loads((legacy_dir / "pivots.json").read_text(encoding="utf-8"))
    with connection(f"xlsx:///{export}") as conn:
        raw = report.load(conn, "")
    data = report.calculate(raw)
    rep = Report()
    compare_figures(rep, charts, data)
    compare_tables(rep, pivots, data, raw)
    print("\n".join(rep.lines))
    print(f"\n{rep.failures} difference(s)")
    return 1 if rep.failures else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2])))
