"""Property-based tests: on random AGS exports (tests/strategies.py) the tool must give what the
legacy Excel tool's rules give (tests/legacy_reference.py), for every figure series and table.

Each example goes the whole way: export workbook -> xlsx reader -> calculations -> figures/tables.
"""

import tempfile
from collections import Counter
from pathlib import Path

import legacy_reference as ref
import matplotlib
import pytest
from hypothesis import HealthCheck, given, settings
from strategies import ags_export

from plottool import report
from plottool.data.db import connection
from plottool.demo_data import write_export
from plottool.figures import catalog, scatter
from plottool.figures.excel import chart_format
from plottool.tables import stats

matplotlib.use("Agg")
# max_examples comes from the hypothesis profile (tests/conftest.py)
SETTINGS = settings(deadline=None, suppress_health_check=[HealthCheck.too_slow])


def run_tool(tables):
    with tempfile.TemporaryDirectory() as tmp:
        path = write_export(Path(tmp) / "export.xlsx", tables)
        with connection(f"xlsx:///{path}") as conn:
            raw = report.load(conn, "")
    return raw, report.calculate(raw)


def norm(v):
    return None if v is None else round(float(v), 9)


def drawn_series(spec, data):
    job = report.figure_jobs(data, [spec.id])[0]
    fig = job.make(job.df, **job.kwargs)
    out = {}
    for line in fig.axes[0].lines:
        if line.get_label().startswith("_") or line.get_label() in ("A-line", "U-line"):
            continue
        out[line.get_label()] = {
            "points": Counter(zip(map(norm, line.get_xdata()), map(norm, line.get_ydata()))),
            "style": (
                line.get_marker(),
                float(line.get_markersize()),
                matplotlib.colors.to_hex(line.get_markerfacecolor()).upper(),
                matplotlib.colors.to_hex(line.get_markeredgecolor()).upper(),
            ),
        }
    return out


@given(ags_export())
@SETTINGS
def test_derived_columns_follow_legacy_import(tables):
    _, data = run_tool(tables)
    expected = ref.datasets(tables)
    cols = ["LOCA_ID", "Depth", "Level", "GEOL_LEG_C", "WETH_WETH_C", "WETH_GEOL", "LVL_CAT", "Level_ID", "Depth_ID"]
    for name, rows in expected.items():
        extra = [
            c
            for c in ("TYPE", "LEGEND", "DUW_BUW", "RUCS_E50", "RUCS_STR")
            if c in data[name].columns and rows and c in rows[0]
        ]
        want = Counter(tuple(norm(r[c]) if isinstance(r[c], float) else r[c] for c in cols + extra) for r in rows)
        got = Counter(
            tuple(norm(v) if isinstance(v, float) else v for v in row) for row in data[name].select(cols + extra).rows()
        )
        assert got == want, name


@given(ags_export())
@settings(SETTINGS, max_examples=min(25, SETTINGS.max_examples))
def test_every_scatter_series_like_legacy(tables):
    _, data = run_tool(tables)
    expected = ref.datasets(tables)
    for spec in catalog.FIGURES:
        if spec.kind not in ("scatter", "plasticity"):
            continue
        p = spec.params
        rows = ref.after_apply_filter(spec.dataset, expected[spec.dataset])
        axes = chart_format(spec.legacy)
        want = ref.series(rows, p["x"], p["y"], p["category"], axes["x_axis"].get("log"), axes["y_axis"].get("log"))
        got = drawn_series(spec, data)
        assert list(got) == list(want), f"{spec.id}: series order"
        values = sorted({r[p["category"]] for r in rows if r[p["category"]] is not None}, key=ref.excel_sort_key)
        for cat, pts in want.items():
            assert got[cat]["points"] == Counter((norm(x), norm(y)) for x, y in pts), f"{spec.id}: {cat}"
            marker, size, fill, edge = ref.marker(p["category"], cat, values)
            # matplotlib size that draws as large as Excel's (measured, figures/scatter.py)
            assert got[cat]["style"] == (marker, pytest.approx(scatter.marker_size(marker, size)), fill, edge), (
                f"{spec.id}: {cat} style"
            )


@given(ags_export())
@SETTINGS
def test_every_statistics_table_like_legacy(tables):
    raw, data = run_tool(tables)
    expected = ref.datasets(tables)
    depth_index = ref.geology_index(tables["GEOL"])
    results = {spec.id: df for spec, df in report.tables(data, raw)}
    for spec in stats.TABLES:
        if spec.kind != "stats":
            continue
        p = spec.params
        want = ref.stats_table(
            expected[spec.dataset],
            p["value"],
            p["by"],
            ref.DECIMALS[spec.id],
            depth_index if ref.depth_ordered(p["by"]) else None,
            p.get("where"),
        )
        df = results[spec.id]
        key_cols = [stats.GROUP_LABELS.get(b, b) for b in p["by"]]
        assert [tuple(r) for r in df.select(key_cols).rows()] == [k for k, _ in want], f"{spec.id}: rows"
        u = f" [{p['unit']}]"
        names = {
            "n": "No. Tests",
            "min": f"Min{u}",
            "max": f"Max{u}",
            "mean": f"Mean{u}",
            "sd": f"St. Dev{u}",
            "p_lo": f"P5{u}",
            "p_mid": f"P40{u}",
            "p_hi": f"P95{u}",
        }
        for row, (_, s) in zip(df.to_dicts(), want):
            for key, col in names.items():
                same = row[col] == pytest.approx(s[key], abs=1e-9, nan_ok=True)
                assert same or (row[col] is None and s[key] is None), f"{spec.id} {row} {key}"


@given(ags_export())
@SETTINGS
def test_weathering_distribution_like_legacy(tables):
    raw, data = run_tool(tables)
    results = {spec.id: df for spec, df in report.tables(data, raw, ["t_weth", "t_weth_cl", "t_frac"])}
    weth = lambda rows: [{**r, "cls": f"H{r['WETH_WETH']}"} for r in rows]  # noqa: E731
    for tid, intervals, top, base in (
        ("t_weth", weth(tables["WETH"]), "WETH_TOP", "WETH_BASE"),
        ("t_weth_cl", weth(ref.with_core_loss(tables["WETH"])), "WETH_TOP", "WETH_BASE"),
        ("t_frac", [{**r, "cls": f"FI{r['FRAC_FI']}"} for r in tables["FRAC"]], "FRAC_FROM", "FRAC_TO"),
    ):
        df = results[tid]
        want = ref.thickness_shares(intervals, "cls", top, base)
        if not want:
            continue
        overall = df.row(0, named=True)
        assert overall["Geology"] == "All"
        assert overall["Thickness (m)"] == pytest.approx(sum(r[base] - r[top] for r in intervals)), tid
        for c, share in want.items():
            assert overall[f"{c} (%)"] == pytest.approx(share, abs=1e-9), tid
    # per geology unit (without core loss): whole intervals under the geology at their top
    per_unit = {r["Geology"]: r for r in results["t_weth"].iter_rows(named=True)}
    for unit, classes in ref.weathering_by_unit(tables).items():
        total = sum(classes.values())
        if not total:
            continue
        assert per_unit[unit]["Thickness (m)"] == pytest.approx(total), unit
        for c, t in classes.items():
            assert per_unit[unit][f"{c} (%)"] == pytest.approx(100 * t / total, abs=1e-9), unit


@given(ags_export())
@SETTINGS
def test_grag_compact_table_like_legacy_dax(tables):
    raw, data = run_tool(tables)
    df = report.tables(data, raw, ["t_grag_compact"])[0][1]
    columns = list(stats.BY_ID["t_grag_compact"].params["columns"])
    want = ref.grag_compact(ref.datasets(tables)["GRAG"], ref.geology_index(tables["GEOL"]), columns)
    assert [tuple(r) for r in df.rows()] == want


@given(ags_export())
@SETTINGS
def test_averages_table_like_legacy_dax(tables):
    raw, data = run_tool(tables)
    df = report.tables(data, raw, ["t_averages"])[0][1]
    want = ref.averages(ref.datasets(tables), tables)
    got = {r[0]: list(r[1:]) for r in df.rows()}
    assert sorted(got, key=lambda u: (u == "NA", u)) == list(got)  # alphabetical, NA last
    assert set(got) == set(want)
    for unit, values in want.items():
        assert got[unit] == pytest.approx(values, abs=1e-9, nan_ok=True), unit


@given(ags_export())
@SETTINGS
def test_invariants(tables):
    raw, data = run_tool(tables)
    for spec, df in report.tables(data, raw):
        if spec.kind == "thickness":
            pct = [c for c in df.columns if c.endswith("(%)")]
            for row in df.iter_rows(named=True):  # every row is a distribution
                assert sum(row[c] for c in pct) == pytest.approx(100, abs=1e-6), spec.id
        elif spec.kind == "stats":
            unit = spec.params["unit"]
            n = data[spec.dataset]
            if "where" in spec.params:
                n = n.filter(n[spec.params["where"][0]] == spec.params["where"][1])
            assert df["No. Tests"].sum() == n[spec.params["value"]].drop_nulls().len(), spec.id
            for row in df.iter_rows(named=True):
                lo, mid, hi = row[f"P5 [{unit}]"], row[f"P40 [{unit}]"], row[f"P95 [{unit}]"]
                assert lo <= mid <= hi, spec.id
                slack = 0.5  # percentiles are rounded, min/max are not
                assert row[f"Min [{unit}]"] - slack <= lo and hi <= row[f"Max [{unit}]"] + slack, spec.id
