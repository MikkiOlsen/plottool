"""Compare the legacy Excel tool's output (from tools/legacy/legacy_run.py) with this tool, on the same
AGS export. Prints a report and exits non-zero if anything differs.

    uv run python tools/legacy/legacy_compare.py data/legacy-export.xlsx out/legacy

Figures: every series of every legacy chart against the matching figure (FigureSpec.legacy):
name, order, every point, marker, size, fill and edge colour (PSD: line colour, weight, dash).
Tables: every legacy pivot against the matching table, cell by cell.
"""

import functools
import json
import math
import sys
from collections import Counter
from pathlib import Path

import matplotlib
import polars as pl

matplotlib.use("Agg")

from plottool import report
from plottool.data.db import connection
from plottool.figures import catalog, scatter, styles

EXCEL_MARKERS = {1: "s", 2: "D", 3: "^", 5: "*", 8: "o", 9: "+", -4168: "x", -4115: "_", -4118: "."}
# MsoLineDashStyle -> the dash pattern styles.json uses (in line widths)
EXCEL_DASH = {
    1: None,
    2: (1, 1),
    3: (0.001, 2),
    4: (4, 3),
    5: (4, 3, 1, 3),
    6: (4, 3, 1, 3, 1, 3),
    7: (8, 3),
    8: (8, 3, 1, 3),
    9: (8, 3, 1, 3, 1, 3),
}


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
        self.lines, self.failures, self.known_bugs = [], 0, 0

    def ok(self, what: str):
        self.lines.append(f"  OK    {what}")

    def diff(self, what: str, detail: str = ""):
        self.failures += 1
        self.lines.append(f"  DIFF  {what}" + (f"\n          {detail}" if detail else ""))

    def known(self, what: str, bug: int, detail: str = ""):
        """A difference that is a documented legacy bug (docs/legacy/rules.md), not a new-tool error."""
        self.known_bugs += 1
        self.lines.append(f"  KNOWN {what}: legacy bug {bug}" + (f"\n          {detail}" if detail else ""))

    def note(self, what: str):
        self.lines.append(f"  NOTE  {what}")

    def head(self, what: str):
        self.lines.append(f"\n{what}")


def out_of_range_band(v) -> bool:
    """Legacy bug 2: a level outside the Settings limits gets "-6 to NA" / " to NA"; the new tool
    says "> 6" / "< −6" / "> −3"."""
    return isinstance(v, str) and (v.endswith(" to NA") or v[:1] in "<>")


def band_key(v):
    return "outside the limits" if out_of_range_band(v) else v


def legacy_pivot_order(keys: list[tuple], legacy_label: str | None) -> list[tuple]:
    """Legacy bug 2: the pivots sort zero-padded band labels as text, ignoring the minus sign,
    descending ("06 to 04", "-02 to -04", "00 to -02"), and give every level outside the limits one
    label (legacy_label, e.g. "-6 to NA"). Other columns: alphabetical, NA last."""

    def text(label):
        if out_of_range_band(label) and legacy_label:
            label = legacy_label
        return " to ".join(
            f"{abs(float(p)):02g}" if p.lstrip("-").replace(".", "").isdigit() else p for p in str(label).split(" to ")
        )

    def compare(a: tuple, b: tuple) -> int:
        for x, y in zip(a, b):
            if " to " in str(x) or out_of_range_band(x):  # a band column: text, descending
                x, y = text(y), text(x)
            else:
                x, y = (x == "NA", x), (y == "NA", y)
            if x != y:
                return -1 if x < y else 1
        return 0

    return sorted(keys, key=functools.cmp_to_key(compare))


def last_category(spec, data) -> str | None:
    """Legacy bug 1 only touches the alphabetically last category of the chart's data."""
    values = data[spec.dataset][spec.params["category"]].unique().to_list()
    cats = styles.order_categories(spec.params["category"], values)
    return cats[-1] if cats else None


def new_series(spec, data) -> tuple[list[dict], list[str]]:
    """What the new tool draws, read back from the matplotlib figure: the series and the legend."""
    # the legacy runs don't press "Apply filter" (bug 7), so their charts keep the NA rows too
    job = report.figure_jobs(data, [spec.id], legacy_filter=False)[0]
    fig = job.make(job.df, **job.kwargs)
    ax = fig.axes[0]
    out = []
    for line in ax.lines:
        if spec.kind == "grain_size":
            if line.get_zorder() != 3:
                continue  # fraction band ticks
        elif line.get_label().startswith("_") or line.get_label() in ("A-line", "U-line"):
            continue
        out.append(
            {
                "name": line.get_label(),
                "x": list(line.get_xdata()),
                "y": list(line.get_ydata()),
                "marker": line.get_marker(),
                "size": line.get_markersize(),
                "fill": mpl_colour(line.get_markerfacecolor()),
                "edge": mpl_colour(line.get_markeredgecolor()),
                "line_colour": mpl_colour(line.get_color()),
                "line_weight": line.get_linewidth(),
                "dashes": tuple(line._unscaled_dash_pattern[1]) if line.get_linestyle() == "--" else None,
            }
        )
    legend = [t.get_text() for t in fig.legends[0].get_texts()] if fig.legends else []
    return out, [name for name in legend if name != "Background"]


def compare_legend(rep: Report, name: str, legacy: dict, new_legend: list[str]):
    """Excel has a legend entry for every series, also one without a plottable point; the new tool
    only lists the series it draws, so the legacy entries without points (bug 8's phantom "H - NA"
    among them) are left out here. The legacy tool deletes its helper series (Keep_, Cloud_) and the
    PSD's repeated sample names (X9X9)."""
    old_all = [
        s
        for s in sorted(legacy["series"], key=lambda s: s["plot_order"])
        if s["name"] and not s["name"].startswith(("Keep_", "Cloud_", "Background", "X9X9"))
    ]
    drawn = {s["name"] for s in old_all if points(s["x"], s["y"])}
    old = [n for n in dict.fromkeys(s["name"] for s in old_all) if n in drawn]
    if old == new_legend:
        rep.ok(f"{name}: legend {len(old)} entries with points, same order")
    else:
        rep.diff(f"{name}: legend", f"legacy {old}\n          new    {new_legend}")


def compare_scatter(rep: Report, name: str, legacy: dict, new: list[dict], last: str | None):
    """last: the alphabetically last category of the chart's data (legacy bug 1 only touches that one)."""
    old = [s for s in legacy["series"] if not s["name"].startswith(("Keep_", "Cloud_", "Background"))]
    old = [s for s in old if points(s["x"], s["y"])]  # a series with no plottable point draws nothing
    old_names = [s["name"] for s in sorted(old, key=lambda s: s["plot_order"])]
    new_names = [s["name"] for s in new]
    if old_names != new_names:
        # bug 1: the last category, without a plottable point of its own, borrows the row above
        if old_names == new_names + [last] or new_names == old_names + [last]:
            rep.known(f"{name}: series {last!r}", 1, f"legacy {old_names}\n          new    {new_names}")
        else:
            rep.diff(f"{name}: series", f"legacy {old_names}\n          new    {new_names}")
        return
    bad, bug1 = [], []
    for o, n in zip(sorted(old, key=lambda s: s["plot_order"]), new):
        po, pn = points(o["x"], o["y"]), points(n["x"], n["y"])
        if po != pn:
            # bug 1: one point too many (borrowed from the row above) or too few (the table's last row)
            (bug1 if o["name"] == last and sum(((po - pn) + (pn - po)).values()) == 1 else bad).append(
                f"{o['name']}: points legacy-only {sorted((po - pn).elements())[:4]} "
                f"new-only {sorted((pn - po).elements())[:4]}"
            )
        marker = EXCEL_MARKERS.get(o["marker"], o["marker"])
        # the new tool draws Excel's size N with the matplotlib size that looks as large (figures/scatter.py)
        size_o = round(scatter.marker_size(marker, float(o["size"])), 6)
        look_o = (marker, size_o, excel_colour(o["fill"]), excel_colour(o["edge"]))
        look_n = (n["marker"], round(float(n["size"]), 6), n["fill"], n["edge"])
        # the legacy fallback (black square) is not copied: those series get matplotlib's colours
        legacy_fallback = (marker, float(o["size"])) in (("s", 15.0), ("s", 10.0)) and look_o[2:] == ("#000000",) * 2
        if look_o != look_n and not legacy_fallback:
            bad.append(f"{o['name']}: style legacy {look_o} new {look_n}")
    n_pts = sum(sum(points(s["x"], s["y"]).values()) for s in old)
    if bad:
        rep.diff(f"{name}: {len(old)} series", "\n          ".join(bad + bug1))
    elif bug1:
        rep.known(f"{name}: points of {last!r}", 1, "\n          ".join(bug1))
    else:
        rep.ok(f"{name}: {len(old)} series, {n_pts} points, same order, markers and colours")


def compare_psd(rep: Report, name: str, legacy: dict, new: list[dict]):
    old = [s for s in legacy["series"] if not s["name"].startswith(("Keep_", "Cloud_")) and points(s["x"], s["y"])]
    old_curves = Counter(frozenset(points(s["x"], s["y"]).items()) for s in old)
    new_curves = Counter(frozenset(points(s["x"], s["y"]).items()) for s in new)
    if old_curves != new_curves:
        missing = [dict(c) for c in old_curves - new_curves]
        detail = f"legacy {len(old)} curves, new {len(new)}; legacy curves not in new: " + "; ".join(
            f"{len(c)} points" for c in missing
        )
        # bug 1: the last curve (last sample in the table) lacks its last point (largest sieve size)
        last = points(new[-1]["x"], new[-1]["y"]) if new else Counter()
        cut = Counter(dict(sorted(last.items())[:-1]))
        if old_curves - new_curves == Counter([frozenset(cut.items())]) and new_curves - old_curves == Counter(
            [frozenset(last.items())]
        ):
            rep.known(f"{name}: last curve", 1, detail)
        else:
            rep.diff(f"{name}: curves", detail)
    by_points = {frozenset(points(s["x"], s["y"]).items()): s for s in new}
    bad, matched = [], 0
    for o in old:
        n = by_points.get(frozenset(points(o["x"], o["y"]).items()))
        if n is None:
            continue
        matched += 1
        look_o = (
            excel_colour(o["line_colour"]),
            round(float(o["line_weight"]), 2),
            EXCEL_DASH.get(o["line_dash"], o["line_dash"]),
        )
        look_n = (n["line_colour"], round(n["line_weight"], 2), n["dashes"])
        if look_o != look_n:
            bad.append(f"{o['name']}: legacy {look_o} new {look_n}")
    if bad:
        rep.diff(f"{name}: line styles", "\n          ".join(bad[:6]))
    else:
        rep.ok(f"{name}: {matched} matching curves have the same line colour, weight and dash")


def compare_bars(rep: Report, spec, legacy: dict, data: dict):
    """The induration bar charts (legacy pivot charts): % per class (Chart 5 / 6 / 15 / 16, Chart 5 / 15
    for the one geology unit in their title), or % per class and 1 m level band (Chart 14 / 17)."""
    name = f"{spec.id} ({spec.legacy})"
    old = {}  # (category, series) -> %
    for s in legacy["series"]:
        xs = s["x"] if isinstance(s["x"], list) else [s["x"]]
        ys = s["y"] if isinstance(s["y"], list) else [s["y"]]
        for x, y in zip(xs, ys):
            if num(y):  # an empty pivot cell is no bar
                old[(str(x), s["name"] if spec.kind == "class_vs_level" else "")] = num(y)
    jobs = report.figure_jobs(data, [spec.id])
    if spec.params.get("by_geology"):  # the legacy chart shows the unit in its title
        unit = (legacy.get("title") or "").rsplit(" - ", 1)[-1]
        jobs = [j for j in jobs if j.kwargs.get("unit") == unit]
    if not jobs:
        rep.diff(f"{name}: no new figure", f"legacy title {legacy.get('title')!r}")
        return
    job = jobs[0]
    ax = job.make(job.df, **job.kwargs).axes[0]
    new = {}
    if spec.kind == "class_vs_level":
        bands = ax.yaxis.get_major_formatter()
        for container in ax.containers:
            for i, bar in enumerate(container.patches):
                if bar.get_width():
                    new[(bands(i, None), container.get_label())] = round(100 * bar.get_width(), 9)
    else:
        classes = ax.xaxis.get_major_formatter()
        for i, bar in enumerate(ax.containers[0].patches if ax.containers else []):
            new[(classes(i, None), "")] = round(bar.get_height(), 9)
    if not old and new and "_cl" in spec.id:  # bug 4: the legacy WETH_CL import fails on an AGS export
        rep.known(f"{name}: legacy chart is empty", 4, f"new figure has {len(new)} bars")
        return
    if set(old) != set(new) or not all(close(old[k], new[k]) for k in old):
        legacy_only = {k: v for k, v in old.items() if k not in new or not close(v, new[k])}
        new_only = {k: v for k, v in new.items() if k not in old or not close(v, old[k])}
        # bug 9: Chart 5 / 6 drop H1 (their data range starts one column into the pivot)
        if not legacy_only and list(new_only) == [("H1", "")] and spec.legacy in ("Chart 5", "Chart 6"):
            rep.known(f"{name}: bar H1", 9, f"new {new_only}")
        else:
            rep.diff(f"{name}: bars", f"legacy-only {legacy_only}\n          new-only    {new_only}")
    else:
        rep.ok(f"{name}: {len(old)} bars, same values")


def compare_figures(rep: Report, charts: dict, data: dict):
    rep.head("FIGURES")
    for spec in catalog.FIGURES:
        legacy = charts.get(spec.legacy)
        if legacy is None:
            rep.note(f"{spec.id}: no legacy chart named {spec.legacy!r}")
            continue
        if spec.kind in ("class_distribution", "class_vs_level"):
            compare_bars(rep, spec, legacy, data)
            continue
        new, legend = new_series(spec, data)
        compare_legend(rep, f"{spec.id} ({spec.legacy})", legacy, legend)
        if spec.kind == "grain_size":
            compare_psd(rep, f"{spec.id} ({spec.legacy})", legacy, new)
        else:
            compare_scatter(rep, f"{spec.id} ({spec.legacy})", legacy, new, last_category(spec, data))


# new table id -> legacy pivot (Tables_Soil / Tables_Rock)
STATS_PIVOTS = {
    "t_lnmc": "Tables_Soil!PivotTable1",
    "t_ivan": "Tables_Soil!PivotTable5",
    "t_ivan_lvl": "Tables_Soil!PivotTable2",
    "t_llpl": "Tables_Soil!PivotTable3",
    "t_ispt": "Tables_Soil!PivotTable6",
    "t_rwco": "Tables_Rock!PivotTable5",
    "t_rucs_mc": "Tables_Rock!PivotTable6",
    "t_iden": "Tables_Rock!pvtIDEN",
    "t_rden": "Tables_Rock!PivotTable7",
    "t_ucs_weth": "Tables_Rock!PivotTable3",
    "t_ucs_lvl": "Tables_Rock!PivotTable4",
    "t_rten": "Tables_Rock!PivotTable10",
    "t_e50_ep": "Tables_Rock!PivotTable8",
    "t_e50_sg": "Tables_Rock!PivotTable14",
    "t_rqd": "Tables_Rock!PivotTable9",
}
STAT_NAMES = {
    "No. Tests": "n",
    "Min": "min",
    "Max": "max",
    "Mean": "mean",
    "St. Dev": "sd",
    "xth percentile": "p_lo",
    "yth percentile": "p_mid",
    "zth percentile": "p_hi",
    "P5": "p_lo",
    "P40": "p_mid",
    "P95": "p_hi",
}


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
    new_stats = [
        {new_stat_cols[c]: v for c, v in row.items() if c in new_stat_cols}
        for row in df.select(list(new_stat_cols)).to_dicts()
    ]
    clean = True
    if set(keys) != set(new_keys):
        clean = False
        detail = f"legacy-only {sorted(set(keys) - set(new_keys))} new-only {sorted(set(new_keys) - set(keys))}"
        # bug 2: the band of levels outside the Settings limits has another label
        if {tuple(map(band_key, k)) for k in keys} == {tuple(map(band_key, k)) for k in new_keys}:
            rep.known(f"{tid}: groups outside the level band limits", 2, detail)
        else:
            rep.diff(f"{tid}: groups", detail)
    by_key = {tuple(map(band_key, k)): s for k, s in zip(new_keys, new_stats)}
    # bug 2: levels above and below the limits are one legacy row, two new rows: not comparable
    merged = {k for k, c in Counter(tuple(map(band_key, k)) for k in new_keys).items() if c > 1}
    if merged:
        rep.known(
            f"{tid}: values of {sorted(merged)}",
            2,
            "levels above and below the band limits are one legacy group (one label), two new groups",
        )
    bad, swapped = [], []
    for k, s in zip(keys, stats):
        n = by_key.get(tuple(map(band_key, k)))
        if n is None or tuple(map(band_key, k)) in merged:
            continue
        for name in names:
            if not close(s[name], n.get(name)):
                bad.append(f"{k} {name}: legacy {s[name]} new {n.get(name)}")
                # bug 3: the IDEN pivot shows P95 as "Range, Min" and P5 as "Range, Max"
                other = {"p_lo": "p_hi", "p_hi": "p_lo"}.get(name)
                if other and close(s[name], n.get(other)):
                    swapped.append(bad[-1])
    if bad and len(swapped) == len(bad):
        rep.known(f"{tid}: P5 / P95", 3, "\n          ".join(swapped[:4]))
    elif bad:
        clean = False
        rep.diff(f"{tid}: values", "\n          ".join(bad[:8]))
    keyed = [tuple(map(band_key, k)) for k in keys]
    common = [k for k in keyed if k in by_key]
    new_order = [k for k in (tuple(map(band_key, k)) for k in new_keys) if k in set(keyed)]
    if common != new_order:
        clean = False
        detail = f"legacy {common}\n          new    {new_order}"
        legacy_label = next((v for k in keys for v in k if out_of_range_band(v)), None)
        wanted = set(keyed)
        expected = [
            tuple(map(band_key, k))
            for k in legacy_pivot_order(new_keys, legacy_label)
            if tuple(map(band_key, k)) in wanted
        ]
        if common == list(dict.fromkeys(expected)):  # out-of-range bands of one unit are one legacy row
            rep.known(f"{tid}: row order (band labels sorted as text)", 2, detail)
        else:
            rep.diff(f"{tid}: row order", detail)
    if clean and not bad:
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
        if tid.startswith("t_weth_cl"):  # bug 4: the legacy WETH_CL import fails on an AGS export
            rep.known(f"{tid}: legacy pivot is empty", 4, f"new tool has {df.height} rows")
        else:
            rep.diff(f"{tid}: legacy pivot is empty", f"new tool has {df.height} rows")
        return
    new = {norm_key(r[key]): r for r in df.to_dicts()}
    lk = [k for k in legacy if k not in skip_keys]
    nk = [k for k in new if (k not in skip_keys and k in legacy) or (k == "All" and "All" in legacy)]
    if set(lk) - set(new):
        rep.diff(f"{tid}: rows", f"legacy-only {sorted(set(lk) - set(new))}")
    bad = [
        f"{k} {c}: legacy {v} new {new[k][c]}"
        for k in lk
        if k in new
        for c, v in legacy[k].items()
        if not close(v, new[k][c])
    ]
    cols = sorted({c for row in legacy.values() for c in row})
    if bad:
        rep.diff(f"{tid}: values", "\n          ".join(bad[:8]))
    else:
        rep.ok(
            f"{tid}: {len(lk)} rows x {len(cols)} columns, same values"
            + ("" if [k for k in lk if k in new] == [k for k in nk if k in lk] else " (row order differs)")
        )


def compare_tables(rep: Report, pivots: dict, data, raw):
    rep.head("TABLES")
    results = {spec.id: df for spec, df in report.tables(data, raw)}
    for tid, pivot_name in STATS_PIVOTS.items():
        compare_stats(rep, f"{tid} ({pivot_name})", pivots[pivot_name], results[tid])

    # GRAG: the legacy pivot has a total row per fraction ("GRAG_CLAY") above its units
    grag = pivots["Tables_Soil!pvtGRAG_Full"]["values"]
    fractions = {
        "GRAG_CLAY": "Clay",
        "GRAG_FINE": "Fines",
        "GRAG_GRAV": "Gravel",
        "GRAG_SAND": "Sand",
        "GRAG_SILT": "Silt",
    }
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
    points = pivot_matrix(
        pivots["Tables_Soil!pvtPointTable"],
        {
            "East [m UTM32]": "North",
            "North [m UTM32]": "East",
            "Ground level [m DVR90]": "Elevation",
            "Borehole Depth [m]": "Hole depth",
            "Depth top [m DVR90]": "Top (m)",
            "Depth base [m DVR90]": "Base (m)",
            "Thickness [m]": "Thickness (m)",
        },
    )
    compare_matrix(rep, "t_points (pvtPointTable)", points, results["t_points"], "Point")
    rep.note("t_points: the legacy table also has Level top / Level base [m DVR90] columns")

    for tid, overall, per_unit, classes in [
        ("t_weth", "PivotTable1", "pivIndDist", ["H1", "H2", "H3", "H4", "H5"]),
        ("t_weth_cl", "PivotTable15", "PivotTable18", ["H0", "H1", "H2", "H3", "H4", "H5"]),
        ("t_frac", "PivotTable13", "PivotTable16", ["FI1", "FI2", "FI3", "FI4", "FI5"]),
    ]:
        names = {
            "H0": "Core Loss",
            "FI1": "FI [0,1]",
            "FI2": "FI ]1,2]",
            "FI3": "FI ]2,3]",
            "FI4": "FI ]3,4]",
            "FI5": "FI ]4,5]",
        }
        cols = {names.get(c, c): f"{c} (%)" for c in classes}
        legacy = {
            **pivot_matrix(pivots[f"Tables_Rock!{overall}"], cols, key_col=None),
            **pivot_matrix(pivots[f"Tables_Rock!{per_unit}"], cols),
        }
        if legacy and all(v is None for row in legacy.values() for v in row.values()):
            legacy = {}
        compare_matrix(rep, f"{tid} ({overall} + {per_unit})", legacy, results[tid], "Geology")

    averages = pivot_matrix(
        pivots["Tables_Rock!PivotTable2"],
        {
            "RTEN TENS UCSavg": "Tensile strength (MPa)",
            "RUCS UCS UCSavg": "UCS (MPa)",
            "RUCS YNG \nLarge Strain (Eavg)": "E50 end plates (MPa)",
            "RUCS YNG \nSmall Strain (Eavg)": "E50 strain gauges (MPa)",
        },
    )
    compare_matrix(rep, "t_averages (PivotTable2)", averages, results["t_averages"], "Geology")


def cell(v, column: str = ""):
    """One value of a data row, comparable between the legacy tables and the new datasets: Excel
    stores "2" as the number 2 and an error (#N/A) as a negative code; level bands are zero-padded."""
    if column == "LVL_CAT" and v is not None:
        return norm_key(v)
    if isinstance(v, str):
        try:
            v = float(v)
        except ValueError:
            return None if v == "" else v
    if v is None or isinstance(v, bool) or (isinstance(v, float) and math.isnan(v)):
        return v if isinstance(v, bool) else None
    if -2146826300 < v < -2146826200:  # #NULL!, #DIV/0!, #VALUE!, #REF!, #NAME?, #NUM!, #N/A
        return None
    return round(float(v), 6)


def compare_datasets(rep: Report, tables: dict, data: dict):
    """The legacy tool's imported tables (with its derived columns: Level, geology and weathering at
    each depth, level category, legend, layer thickness ...) row by row against the new datasets."""
    rep.head("DATASETS (the legacy import rules)")
    for name, rows in tables.items():
        if name not in data or name == "WETH_CL" or not isinstance(rows, list) or not rows:
            continue  # WETH_CL: the legacy import fails on an AGS export (legacy bug 4)
        header = [str(h) for h in rows[0]]
        if "PointID" not in header:
            continue
        new = data[name].rename({"LOCA_ID": "PointID"}) if "LOCA_ID" in data[name].columns else data[name]
        cols = [c for c in header if c in new.columns]
        idx = [header.index(c) for c in cols]
        # dropped: the template's "temp" row and the empty last row (legacy bug 8)
        body = [r for r in rows[1:] if r[header.index("PointID")] not in (None, "", "temp")]
        old = Counter(tuple(cell(r[i], c) for i, c in zip(idx, cols)) for r in body)
        got = Counter(tuple(cell(v, c) for v, c in zip(row, cols)) for row in new.select(cols).rows())
        if old == got:
            rep.ok(f"{name}: {len(body)} rows x {len(cols)} columns, same values")
            continue
        if "LVL_CAT" in cols:  # bug 2: levels outside the band limits have another label
            i = cols.index("LVL_CAT")

            def relax(rows: Counter, i: int = i) -> Counter:
                return Counter(r[:i] + (band_key(r[i]),) + r[i + 1 :] for r in rows.elements())

            if relax(old) == relax(got):
                rep.known(f"{name}: LVL_CAT of levels outside the band limits", 2)
                continue
        legacy_only, new_only = sorted((old - got).elements(), key=str), sorted((got - old).elements(), key=str)
        # name the columns that differ, for the first row pair with the same point and depth
        detail = f"legacy {len(body)} rows, new {new.height}; {len(legacy_only)} legacy-only, {len(new_only)} new-only"
        keys = [cols.index(c) for c in ("PointID", "Depth") if c in cols]
        for o in legacy_only:
            n = next((n for n in new_only if all(n[k] == o[k] for k in keys)), None)
            if n is not None:
                diffs = [f"{c}: legacy {a!r} new {b!r}" for c, a, b in zip(cols, o, n) if a != b]
                detail += f"\n          e.g. {o[keys[0]]} at {o[keys[-1]]}: " + "; ".join(diffs[:6])
                break
        rep.diff(f"{name}: rows", detail)


def main(export: Path, legacy_dir: Path) -> int:
    charts = json.loads((legacy_dir / "charts.json").read_text(encoding="utf-8"))
    pivots = json.loads((legacy_dir / "pivots.json").read_text(encoding="utf-8"))
    tables = json.loads((legacy_dir / "tables.json").read_text(encoding="utf-8"))
    with connection(f"xlsx:///{export}") as conn:
        raw = report.load(conn, "")
    data = report.calculate(raw)
    rep = Report()
    compare_datasets(rep, tables, data)
    compare_figures(rep, charts, data)
    compare_tables(rep, pivots, data, raw)
    print("\n".join(rep.lines))
    print(f"\n{rep.failures} unexplained difference(s), {rep.known_bugs} known legacy bug(s)")
    return 1 if rep.failures else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2])))
