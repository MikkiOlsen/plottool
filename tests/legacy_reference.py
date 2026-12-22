"""An independent, deliberately literal transcription of the legacy Excel tool's rules, used as
the oracle in the hypothesis tests (test_legacy_rules.py).

It works row by row on plain Python lists, the way the VBA does (modImportData.fncGetData,
proSpecificAdjustments, modCategorize.proCategorize), and computes statistics the way the
Excel/DAX measures do (STDEV.S, PERCENTILE.INC, ROUND). It shares no code with plottool; it
only reads config/styles.json, which holds the legacy Settings sheet.

Where the legacy tool has a known bug, this follows the intended rule and says so:
- series ranges: proCategorize can add the previous category's last row to the last series,
  or drop the last row of the table (docs/legacy/rules.md, bug 1); here every row is plotted once;
- level bands outside the Settings limits: the legacy labels both "-6 to NA"; here "> 6" / "< -6";
- geology NA shows as "(blank)" in the legacy pivots; here "NA".
"""

import json
import math
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from statistics import mean, stdev

CONFIG = json.loads((Path(__file__).parents[1] / "src/plottool/config/styles.json").read_text(encoding="utf-8"))

DEPTH_COLUMN = {
    "LNMC": "SPEC_DPTH",
    "LLPL": "SPEC_DPTH",
    "GRAG": "SPEC_DPTH",
    "GRAT": "SPEC_DPTH",
    "ISPT": "ISPT_TOP",
    "IVAN": "IVAN_DPTH",
    "RUCS": "SPEC_DPTH",
    "RWCO": "SPEC_DPTH",
    "RDEN": "SPEC_DPTH",
    "RTEN": "SPEC_DPTH",
    "IDEN": "IDEN_DPTH",
    "CORE": "CORE_TOP",
    "FRAC": "FRAC_FROM",
    "WETH": "WETH_TOP",
}


# ---------------------------------------------------------------- import (fncGetData)


def layer_value(point, depth, rows, top, base, value):
    """The VBA loop: the first layer with top <= d < base wins; d = base also matches but the
    loop goes on, so a layer starting at d (listed later) overrides it."""
    found = None
    for r in rows:
        if r["LOCA_ID"] != point:
            continue
        if r[top] <= depth < r[base]:
            return r[value]
        if depth == r[base]:
            found = r[value]
    return found


def level_band(level, bands):
    if not bands:
        return None
    fmt = lambda v: f"{v:g}".replace("-", "−")  # noqa: E731
    if level > bands[0]:
        return f"> {fmt(bands[0])}"
    for hi, lo in zip(bands, bands[1:]):
        if hi >= level > lo:
            return f"{fmt(hi)} to {fmt(lo)}"
    return f"< {fmt(bands[-1])}"


def enrich(group, rows, tables):
    loca, geol, weth = tables["LOCA"], tables["GEOL"], tables["WETH"]
    out = []
    for r in rows:
        r = dict(r)
        d = r[DEPTH_COLUMN[group]]
        r["Depth"] = d
        elevation = next((p["LOCA_LOCZ"] for p in loca if p["LOCA_ID"] == r["LOCA_ID"]), None)
        r["Level"] = None if elevation is None or d is None else elevation - d
        g = layer_value(r["LOCA_ID"], d, geol, "GEOL_TOP", "GEOL_BASE", "GEOL_LEG") if d is not None else None
        w = layer_value(r["LOCA_ID"], d, weth, "WETH_TOP", "WETH_BASE", "WETH_WETH") if d is not None else None
        r["GEOL_LEG_C"] = g if g is not None else "NA"
        r["WETH_WETH_C"] = f"H{w}" if w is not None else "NA"
        r["WETH_GEOL"] = f"{r['WETH_WETH_C']} - {r['GEOL_LEG_C']}"
        bands = CONFIG["level_categories"].get(group)
        r["LVL_CAT"] = level_band(r["Level"], bands) if bands and r["Level"] is not None else None
        r["Level_ID"] = None if r["Level"] is None else math.floor(r["Level"])  # VBA Int()
        r["Depth_ID"] = None if d is None else math.floor(d)
        out.append(r)
    return out


def datasets(tables):
    """The legacy data sheets (only the columns the figures and tables use)."""
    ds = {}
    for name in ("LNMC", "LLPL", "GRAG", "GRAT", "ISPT", "IVAN", "RWCO", "RDEN", "IDEN", "CORE", "RTEN"):
        ds[name] = enrich(name, tables[name], tables)
    ds["RUCS_WETH"] = ds["RUCS_GEO"] = enrich("RUCS", tables["RUCS"], tables)
    for r in ds["GRAT"]:
        r["LEGEND"] = f"{r['GEOL_LEG_C']}#{r['SAMP_ID']}"
    for r in ds["IDEN"]:
        r["LEGEND"] = f"{r['LOCA_ID']} - {r['GEOL_LEG_C']}"
    for r in ds["RTEN"]:
        r["Bulk_Density"] = r["RTEN_BDEN"]
    # proSpecificAdjustments: the table is copied below itself with another TYPE
    yng = []
    for kind, e50, strain in (("End plates", "RUCS_LRE50", "RUCS_LSTR"), ("Strain gauges", "RUCS_SRE50", "RUCS_SSTR")):
        for r in ds["RUCS_WETH"]:
            yng.append(
                {**r, "TYPE": kind, "RUCS_E50": r[e50], "RUCS_STR": r[strain], "LEGEND": f"{r['WETH_GEOL']} - {kind}"}
            )
    ds["RUCS_YNG"] = yng
    for name, source, prefix in (("RUCS_DEN", "RUCS_WETH", "RUCS"), ("RDEN_DEN", "RDEN", "RDEN")):
        rows = []
        for kind, col in (("Bulk", f"{prefix}_BUW"), ("Dry", f"{prefix}_DUW")):
            for r in ds[source]:
                rows.append({**r, "TYPE": kind, "DUW_BUW": r[col], "LEGEND": f"{r['GEOL_LEG_C']} - {kind}"})
        ds[name] = rows
    return ds


# ---------------------------------------------------------------- filter (proApplyFilters)

# Settings tblSoilType: which slicers filter which data sheet
SHEET_KIND = {
    **dict.fromkeys(("LNMC", "LLPL", "GRAG", "GRAT", "ISPT", "IVAN"), "Soil"),
    **dict.fromkeys(
        ("RUCS_WETH", "RUCS_GEO", "RUCS_YNG", "RUCS_DEN", "RWCO", "RDEN", "RDEN_DEN", "RTEN", "IDEN", "CORE", "FRAC"),
        "Rock",
    ),
    "WETH": "Other",
    "WETH_CL": "Other",
}


def after_apply_filter(name, rows):
    """ "Apply filter" with nothing deselected: each sheet is AutoFiltered to the slicer items (the
    codes in GEOL / WETH), which never include "NA"; Soil sheets ignore the weathering slicer,
    "Other" sheets both. Charts skip the hidden rows."""
    kind = SHEET_KIND[name]
    return [
        r for r in rows if kind == "Other" or (r["GEOL_LEG_C"] != "NA" and (kind == "Soil" or r["WETH_WETH_C"] != "NA"))
    ]


# ---------------------------------------------------------------- figures (proCategorize)


def excel_sort_key(v):
    return (str(v).lower(), str(v))  # Excel sorts text case-insensitively


def marker(category, value, values):
    """fncFindColor: style row for the value. Without one the legacy tool draws a black square;
    the new tool deliberately takes the next of matplotlib's default colours (tab10) over the
    figure's unstyled values, as a circle of size 6."""
    table = CONFIG.get(category, {}) if category in ("GEOL_LEG_C", "WETH_GEOL", "LEGEND") else {}
    s = table.get(value)
    if s:
        return s["marker"], float(s["size"]), s["fill"].upper(), s["edge"].upper()
    tab10 = [
        "#1F77B4",
        "#FF7F0E",
        "#2CA02C",
        "#D62728",
        "#9467BD",
        "#8C564B",
        "#E377C2",
        "#7F7F7F",
        "#BCBD22",
        "#17BECF",
    ]
    colour = tab10[[v for v in values if v not in table].index(value) % 10]
    return "o", 6.0, colour, colour


def series(rows, x, y, category, xlog=False, ylog=False):
    """One series per category value, in sorted order; points with a number for both x and y
    (and > 0 on a log axis: Excel can't plot the others)."""
    out = {}
    for r in sorted(rows, key=lambda r: excel_sort_key(r[category])):
        xv, yv = r.get(x), r.get(y)
        if xv is None or yv is None or (xlog and xv <= 0) or (ylog and yv <= 0):
            continue
        out.setdefault(r[category], []).append((xv, yv))
    return out


# ---------------------------------------------------------------- tables (Data Model measures)


def excel_round(v, decimals):
    """ROUND: halves away from zero, on the number as Excel shows it (15 significant digits)."""
    if v is None:
        return None
    d = Decimal(f"{v:.15g}")
    q = Decimal(1).scaleb(-decimals)
    return float(d.copy_abs().quantize(q, rounding=ROUND_HALF_UP).copy_sign(d))


def percentile_inc(values, p):
    v = sorted(values)
    rank = p * (len(v) - 1)
    lo = math.floor(rank)
    if lo + 1 >= len(v):
        return v[lo]
    return v[lo] + (rank - lo) * (v[lo + 1] - v[lo])


def stats(values, decimals):
    p = [q / 100 for q in CONFIG["range_percentiles"]]
    r = lambda v: excel_round(v, decimals) if decimals is not None else v  # noqa: E731
    return {
        "n": len(values),
        "min": min(values),
        "max": max(values),
        "mean": r(mean(values)),
        "sd": r(stdev(values)) if len(values) > 1 else None,
        "p_lo": r(percentile_inc(values, p[0])),
        "p_mid": r(percentile_inc(values, p[1])),
        "p_hi": r(percentile_inc(values, p[2])),
    }


def geology_index(geol_rows):
    """dimGEOL: codes by average GEOL_TOP, in order of first appearance on ties; NA excluded."""
    tops = {}
    for r in geol_rows:
        if r["GEOL_LEG"] not in (None, "NA"):
            tops.setdefault(r["GEOL_LEG"], []).append(r["GEOL_TOP"])
    return sorted(tops, key=lambda c: mean(tops[c]))  # sorted() is stable


def band_top(label):
    s = label.replace("−", "-")
    return math.inf if s.startswith(">") else -math.inf if s.startswith("<") else float(s.split(" to ")[0])


# The _Decimal measures of the legacy Data Model, per pivot (docs/legacy/rules.md)
DECIMALS = {
    "t_lnmc": 1,
    "t_ivan": 0,
    "t_ivan_lvl": 0,
    "t_llpl": 1,
    "t_ispt": 1,
    "t_rwco": 1,
    "t_rucs_mc": 1,
    "t_iden": 1,
    "t_rden": 1,
    "t_ucs_weth": 1,
    "t_ucs_lvl": 1,
    "t_rten": 1,
    "t_e50_ep": 0,
    "t_e50_sg": 0,
    "t_rqd": 0,
}


def depth_ordered(by):
    """The pivots with an "Index" column (one row per geology unit) order the units by dimGEOL."""
    return list(by) == ["GEOL_LEG_C"]


def stats_table(rows, value, by, decimals, depth_index=None, where=None):
    groups = {}
    for r in rows:
        if where and r[where[0]] != where[1]:
            continue
        if r.get(value) is None:
            continue
        groups.setdefault(tuple(r[b] for b in by), []).append(r[value])

    def key(k):
        out = []
        for b, v in zip(by, k):
            if b == "GEOL_LEG_C":
                rank = depth_index.index(v) if depth_index and v in depth_index else len(depth_index or [])
                out += [v == "NA", rank if depth_index is not None else 0, v]
            elif b == "LVL_CAT":
                out += [-band_top(v), v]
            else:
                out += [v]
        return out

    return [(k, stats(groups[k], decimals)) for k in sorted(groups, key=key)]


def thickness_shares(intervals, cls, top="WETH_TOP", base="WETH_BASE"):
    """% of logged thickness per class (base - top of each interval)."""
    total, per = 0.0, {}
    for r in intervals:
        t = r[base] - r[top]
        total += t
        per[r[cls]] = per.get(r[cls], 0.0) + t
    return {c: 100 * t / total for c, t in per.items()} if total else {}


def grag_compact(grag_rows, depth_index, columns):
    """measAverage: FORMAT(mean; 0) & line break & " (" min "-" max "), (" st. dev or "-" ")"."""

    def fmt(v):
        return str(int(excel_round(v, 0)))

    cells = {}
    for r in grag_rows:
        for col in columns:
            if r.get(col) is not None:
                cells.setdefault((r["GEOL_LEG_C"], col), []).append(r[col])
    units = {u for u, _ in cells}
    order = sorted(units, key=lambda u: (u == "NA", depth_index.index(u) if u in depth_index else len(depth_index), u))
    out = []
    for u in order:
        row = [u]
        for col in columns:
            v = cells.get((u, col))
            row.append(
                None
                if not v
                else f"{fmt(mean(v))}\n ({fmt(min(v))}-{fmt(max(v))}), ({fmt(stdev(v)) if len(v) > 1 else '-'})"
            )
        out.append(tuple(row))
    return out


def weathering_by_unit(tables):
    """fact_WETH: whole WETH intervals, each under the geology code at its top -> {unit: {class: thickness}}."""
    out = {}
    for r in enrich("WETH", tables["WETH"], tables):
        cls = f"H{r['WETH_WETH']}"
        out.setdefault(r["GEOL_LEG_C"], {}).setdefault(cls, 0.0)
        out[r["GEOL_LEG_C"]][cls] += r["WETH_BASE"] - r["WETH_TOP"]
    return out


def averages(ds, tables):
    """The DAX measures RTEN_TENS_UCSavg, RUCS_UCS_UCSavg, RUCS_YNG_*_Eavg -> {unit: [4 values]}."""
    thick = weathering_by_unit(tables)

    def class_means(rows, value, where=None):
        acc = {}
        for r in rows:
            if (where is None or r["TYPE"] == where) and r.get(value) is not None:
                acc.setdefault((r["GEOL_LEG_C"], r["WETH_WETH_C"]), []).append(r[value])
        return {k: mean(v) for k, v in acc.items()}

    sources = [
        (class_means(ds["RTEN"], "RTEN_TENS"), False),
        (class_means(ds["RUCS_WETH"], "RUCS_UCS"), False),
        (class_means(ds["RUCS_YNG"], "RUCS_E50", "End plates"), True),
        (class_means(ds["RUCS_YNG"], "RUCS_E50", "Strain gauges"), True),
    ]
    out = {}
    for unit, classes in thick.items():
        total = sum(classes.values())
        row = []
        for means, harmonic in sources:
            terms = [(classes[c] / total, means[(unit, c)]) for c in classes if classes[c] > 0 and (unit, c) in means]
            if not terms:
                row.append(None)
            elif harmonic:
                row.append(excel_round(1 / sum(w / m for w, m in terms), 0))
            else:
                row.append(excel_round(sum(excel_round(m, 1) * w for w, m in terms), 1))
        if any(v is not None for v in row):
            out[unit] = row
    return out


def with_core_loss(weth_rows):
    """fncCorrectWETH: gaps between intervals of a point become class 0."""
    rows = sorted(weth_rows, key=lambda r: (r["LOCA_ID"], r["WETH_TOP"]))
    out = []
    for prev, cur in zip([None, *rows], rows):
        if prev and prev["LOCA_ID"] == cur["LOCA_ID"] and prev["WETH_BASE"] < cur["WETH_TOP"]:
            out.append(
                {"LOCA_ID": cur["LOCA_ID"], "WETH_TOP": prev["WETH_BASE"], "WETH_BASE": cur["WETH_TOP"], "WETH_WETH": 0}
            )
        out.append(cur)
    return out
