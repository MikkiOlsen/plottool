"""Tests for the legacy calculation rules (see docs/legacy-inventory.md) and the figures."""

import polars as pl
import pytest

from plottool import report
from plottool.calc import datasets as ds
from plottool.export import to_bytes
from plottool.figures import catalog
from plottool.figures.style import dk_number
from plottool.tables import stats

GEOL = pl.DataFrame({
    "LOCA_ID": ["B1", "B1", "B1", "B2"],
    "GEOL_TOP": [0.0, 2.0, 2.5, 0.0],
    "GEOL_BASE": [2.0, 2.5, 6.0, 3.0],
    "GEOL_LEG_C": ["ML", "FLINT", "BZ", "PS"],
})


@pytest.mark.parametrize("value, decimals, expected", [
    (0.25, None, "0,25"),
    (0.1 + 0.2, None, "0,3"),
    (1234.5, 1, "1.234,5"),
    (-3.0, 0, "−3"),
])
def test_dk_number(value, decimals, expected):
    assert dk_number(value, decimals) == expected


def test_interval_lookup():
    df = pl.DataFrame({"LOCA_ID": ["B1", "B1", "B1", "B2", "B1"], "Depth": [1.0, 2.0, 7.0, 1.0, None]})
    out = ds.interval_lookup(df, GEOL, "GEOL_TOP", "GEOL_BASE", ["GEOL_LEG_C"])
    # depth on a boundary takes the deeper layer; below the last layer -> null; row order kept
    assert out["GEOL_LEG_C"].to_list() == ["ML", "FLINT", None, "PS", None]


def test_flint_gets_next_code():
    out = ds.fix_flint(GEOL, "FLINT", "GEOL_LEG_C")
    assert out["GEOL_LEG_C"].to_list() == ["ML", "FLINT (BZ)", "BZ", "PS"]
    # several flint layers in a row all get the next non-flint code; one at the bottom keeps "FLINT";
    # codes sorting before and after "FLINT" (BZ, PS) are both non-flint
    geol = pl.DataFrame({"LOCA_ID": ["B1"] * 4 + ["B2"] * 2, "GEOL_TOP": [0.0, 1.0, 2.0, 3.0, 0.0, 1.0],
                         "GEOL_GEOL": ["FLINT", "FLINT", "PS", "FLINT", "BZ", "PS"]})
    out = ds.fix_flint(geol, "FLINT")
    assert out["GEOL_GEOL"].to_list() == ["FLINT (PS)", "FLINT (PS)", "PS", "FLINT", "BZ", "PS"]


def test_level_category():
    df = pl.DataFrame({"Level": [7.0, 6.0, 5.0, 4.0, 2.0, -10.0]})
    out = df.select(ds.level_category(pl.col("Level"), [6, 4, 2]))
    assert out.to_series().to_list() == ["> 6", "6 to 4", "6 to 4", "4 to 2", "< 2", "< 2"]  # legacy: hi >= level > lo


def test_core_loss_and_slices():
    weth = pl.DataFrame({"LOCA_ID": ["B1", "B1"], "WETH_TOP": [0.0, 1.0],
                         "WETH_BASE": [0.5, 1.12], "WETH_WETH": [3, 4]})
    cl = ds.with_core_loss(weth)
    assert cl["WETH_WETH"].to_list() == [3, 0, 4]  # gap 0.5-1.0 is core loss
    sliced = ds.slice_intervals(cl, "WETH_TOP", "WETH_BASE")
    thickness = (sliced["WETH_BASE"] - sliced["WETH_TOP"]).sum()
    assert sliced.height == 10 + 10 + 3 and thickness == pytest.approx(1.12)
    touching = pl.DataFrame({"LOCA_ID": ["B1", "B1"], "WETH_TOP": [0.0, 0.5], "WETH_BASE": [0.5, 1.0],
                             "WETH_WETH": [3, 4]})
    assert ds.with_core_loss(touching)["WETH_WETH"].to_list() == [3, 4]  # no gap, no core loss


def test_stacked_datasets(conn):
    raw = report.load(conn, "DEMO-001")
    data = report.calculate(raw)
    assert data["RUCS_YNG"].height == 2 * raw["RUCS"].height
    assert set(data["RDEN_DEN"]["TYPE"]) == {"Bulk", "Dry"}
    first = data["RUCS_YNG"].row(0, named=True)
    assert first["LEGEND"] == f"{first['WETH_GEOL']} - {first['TYPE']}"
    assert (data["LNMC"]["Level"] == data["LNMC"]["Elevation"] - data["LNMC"]["Depth"]).all()


def test_stats_percentiles():
    df = pl.DataFrame({"GEOL_LEG_C": ["ML"] * 21, "v": [float(i) for i in range(21)]})
    row = stats.stats_table(df, "v", ["GEOL_LEG_C"]).row(0, named=True)
    assert row["No. Tests"] == 21 and row["Mean"] == 10
    assert (row["P5"], row["P40"], row["P95"]) == (1.0, 8.0, 19.0)  # same as Excel PERCENTILE.INC


def test_stats_round_like_legacy():
    # values and expected output taken from the legacy tool's LNMC pivot (FYM: 2 samples)
    df = pl.DataFrame({"GEOL_LEG_C": ["FYM", "FYM"], "LNMC_MC": [12.01, 17.91]})
    row = stats.stats_table(df, "LNMC_MC", ["GEOL_LEG_C"], unit="%").row(0, named=True)
    assert (row["Min [%]"], row["Max [%]"]) == (12.01, 17.91)  # min/max are not rounded
    assert (row["Mean [%]"], row["St. Dev [%]"], row["P5 [%]"], row["P40 [%]"], row["P95 [%]"]) == \
        (15.0, 4.2, 12.3, 14.4, 17.6)
    one = stats.stats_table(pl.DataFrame({"GEOL_LEG_C": ["PL"], "v": [14.85]}), "v", ["GEOL_LEG_C"], unit="%")
    assert one["Mean [%]"][0] == 14.9  # Excel rounds the half up, also for 14.85 (14.8499... in binary)


def test_table_row_order_like_legacy():
    # legacy dimGEOL: units by average top depth in GEOL; other pivots: alphabetical, NA last
    geol = pl.DataFrame({"GEOL_LEG": ["FYL", "PS", "PL", "PS", "KSK1", "BZ", "BZ"],
                         "GEOL_TOP": [0.0, 1.0, 1.5, 1.2, 3.0, 2.0, 9.0]})
    assert stats.geology_by_depth(geol) == ["FYL", "PS", "PL", "KSK1", "BZ"]
    df = pl.DataFrame({"GEOL_LEG_C": ["BZ", "NA", "KSK1", "PL"], "v": [1.0, 2.0, 3.0, 4.0]})
    by_depth = stats.stats_table(df, "v", ["GEOL_LEG_C"], depth_order=stats.geology_by_depth(geol))
    assert by_depth["Geology"].to_list() == ["PL", "KSK1", "BZ", "NA"]
    assert stats.stats_table(df, "v", ["GEOL_LEG_C"])["Geology"].to_list() == ["BZ", "KSK1", "PL", "NA"]
    bands = pl.DataFrame({"LVL_CAT": ["0 to −2", "> 6", "6 to 4", "< −6", "2 to 0"], "GEOL_LEG_C": ["ML"] * 5,
                          "v": [1.0] * 5})
    assert stats.stats_table(bands, "v", ["LVL_CAT", "GEOL_LEG_C"])["Level band"].to_list() == \
        ["> 6", "6 to 4", "2 to 0", "0 to −2", "< −6"]


@pytest.mark.parametrize("value, decimals, expected", [
    (14.85, 1, 14.9), (-14.85, 1, -14.9), (0.285, 2, 0.29), (2.675, 2, 2.68), (-0.5, 0, -1.0),
    (5701.4999999999945, 0, 5701.0), (0.0, 1, 0.0), (1234.5, 3, 1234.5), (0.004, 2, 0.0), (99.95, 1, 100.0),
])
def test_excel_round(value, decimals, expected):
    # halves away from zero, also where the binary value is just below the half (0.285 is 0.28499...),
    # but on 15 significant digits, as Excel shows the number (5701.49999999999 is not a half)
    assert pl.select(stats.excel_round(pl.lit(value), decimals)).item() == expected


def test_rounding_is_per_measure():
    # legacy: SPT N to 1 decimal, RQD % to 0 (other % to 1)
    assert stats.BY_ID["t_ispt"].params["decimals"] == 1
    assert stats.BY_ID["t_rqd"].params["decimals"] == 0
    row = stats.stats_table(pl.DataFrame({"GEOL_LEG_C": ["BZ"] * 2, "v": [54.0, 56.8]}), "v", ["GEOL_LEG_C"],
                            unit="%", decimals=0).row(0, named=True)
    assert row["Mean [%]"] == 55.0


def test_filters_follow_legacy_rules(conn):
    data = report.calculate(report.load(conn, "DEMO-001"))
    f = report.apply_filters(data, geology=["BZ"], weathering=["H2"])
    assert set(f["RUCS_WETH"]["WETH_WETH_C"]) == {"H2"}
    assert f["LNMC"].height == 0          # soil: geology filter applies
    assert f["WETH"].height == data["WETH"].height  # 'Other' datasets ignore both
    only_weathering = report.apply_filters(data, weathering=["H2"])
    assert only_weathering["LNMC"].height == data["LNMC"].height  # soil ignores the weathering filter
    assert set(only_weathering["RUCS_WETH"]["WETH_WETH_C"]) == {"H2"}


def test_thickness_table_skips_units_without_thickness():
    df = pl.DataFrame({"GEOL_LEG_C": ["BZ", "CR", "PS"], "WETH_WETH_C": ["H1", "H2", "H3"],
                       "Layer_Thickness": [1.0, 0.0, 3.0]})
    out = stats.thickness_table(df, "WETH_WETH_C", ["H1", "H2", "H3"])
    assert out["Geology"].to_list() == ["All", "BZ", "PS"]
    assert out["Thickness (m)"].to_list() == [4.0, 1.0, 3.0]


def test_points_table():
    loca = pl.DataFrame({"LOCA_ID": ["B2", "B1"], "LOCA_LOCX": [1.0, 2.0], "LOCA_LOCY": [3.0, 4.0],
                         "LOCA_LOCZ": [5.0, 6.0], "LOCA_FDEP": [7.0, 8.0]})
    geol = pl.DataFrame({"LOCA_ID": ["B1", "B1", "B1", "B2"], "GEOL_TOP": [0.0, 2.0, 5.0, 1.0],
                         "GEOL_BASE": [2.0, 5.0, 6.0, 4.0], "GEOL_LEG": ["ML", "BZ", "BZ", "ML"]})
    out = stats.points_table(loca, geol, geology=["BZ"])
    assert out.rows() == [("B1", 2.0, 4.0, 6.0, 8.0, 2.0, 6.0, 4.0), ("B2", 1.0, 3.0, 5.0, 7.0, None, None, None)]
    assert stats.points_table(loca, geol)["Thickness (m)"].to_list() == [6.0, 3.0]


def test_averages_ignore_classes_without_thickness():
    # CR: the class with tests (H3) has no logged thickness, the class with thickness (H2) no tests;
    # PS: no logged thickness at all
    weth = pl.DataFrame({"GEOL_LEG_C": ["BZ", "BZ", "CR", "CR", "PS"], "WETH_WETH_C": ["H2", "H3", "H2", "H3", "H2"],
                         "Layer_Thickness": [2.0, 0.0, 1.0, 0.0, 0.0]})
    tests = pl.DataFrame({"GEOL_LEG_C": ["BZ", "BZ", "CR", "PS"], "WETH_WETH_C": ["H2", "H3", "H3", "H2"],
                          "RTEN_TENS": [2.0, 4.0, 3.0, 1.0], "RUCS_UCS": [20.0, 40.0, 30.0, 10.0],
                          "RUCS_E50": [2000.0, 4000.0, 3000.0, 1000.0]})
    yng = pl.concat([tests.with_columns(pl.lit(t).alias("TYPE")) for t in ("End plates", "Strain gauges")])
    out = stats.averages_table({"WETH": weth, "RTEN": tests, "RUCS_WETH": tests, "RUCS_YNG": yng})
    assert out.rows() == [("BZ", 2.0, 20.0, 2000.0, 2000.0)]


def test_catalog_matches_legacy():
    ids = [f.id for f in catalog.FIGURES]
    assert len(ids) == len(set(ids)) == 43
    assert all(f.dataset in ds.DATASETS for f in catalog.FIGURES)


def test_every_figure_and_table_builds(conn):
    raw = report.load(conn, "DEMO-001")
    data = report.calculate(raw)
    jobs = report.figure_jobs(data, background=data)
    figures = report.render_all(jobs, formats=("svg",))
    assert {job.spec_id for job in jobs} == {f.id for f in catalog.FIGURES}  # every figure in the catalog
    units = report.special.units_in(data["WETH"])
    assert len(figures) == len(catalog.FIGURES) + 2 * (len(units) - 1)  # Chart 5 / 15: one per geology unit
    assert all(f["svg"].lstrip().startswith(b"<?xml") for f in figures.values())
    assert len(report.tables(data, raw)) == len(stats.TABLES)


def test_empty_selection_still_renders(conn):
    data = report.calculate(report.load(conn, "DEMO-001"))
    empty = report.apply_filters(data, locations=[])
    figures = report.render_all(report.figure_jobs(empty), formats=("png",))
    assert len(figures) == len(catalog.FIGURES) - 2  # no geology units: no per-unit charts (Chart 5 / 15)


def test_svg_is_reproducible(conn):
    data = report.calculate(report.load(conn, "DEMO-001"))
    job = report.figure_jobs(data, ["ucs_level"])[0]
    assert to_bytes(job.make(job.df, **job.kwargs), "svg") == to_bytes(job.make(job.df, **job.kwargs), "svg")


def test_charts_leave_out_na_like_legacy_apply_filter(conn):
    data = report.calculate(report.load(conn, "DEMO-001"))
    assert (data["RWCO"]["GEOL_LEG_C"] == "NA").any()  # the demo data has samples below the logged geology
    by_id = {job.spec_id: job for job in report.figure_jobs(data, ["rwco_mc_depth", "ucs_depth", "plasticity"])}
    for job in by_id.values():
        assert not job.df.is_empty()
    rwco, ucs = by_id["rwco_mc_depth"].df, by_id["ucs_depth"].df
    assert "NA" not in rwco["GEOL_LEG_C"].to_list()
    assert not ucs["WETH_GEOL"].str.contains("NA").any()  # rock: weathering NA left out too
    # soil sheets ignore the weathering slicer; the pivot tables keep NA ("(blank)" in the legacy pivots)
    assert ds.legacy_chart_rows("LNMC", data["LNMC"]).height == data["LNMC"].filter(pl.col("GEOL_LEG_C") != "NA").height
    assert "NA" in report.tables(data, report.load(conn, "DEMO-001"), ["t_rwco"])[0][1]["Geology"].to_list()
    # comparing with legacy runs made without "Apply filter": the NA rows stay
    assert (report.figure_jobs(data, ["rwco_mc_depth"], legacy_filter=False)[0].df["GEOL_LEG_C"] == "NA").any()


def test_legend_has_categories_without_points_like_legacy():
    # the legacy charts have a series, and so a legend entry, for every category in their rows
    from plottool.figures.scatter import category_scatter
    from plottool.figures.special import grain_size
    df = pl.DataFrame({"LNMC_MC": [12.0, None], "Depth": [1.0, 2.0], "GEOL_LEG_C": ["ML", "FYM"]})
    fig = category_scatter(df, x="LNMC_MC", y="Depth", category="GEOL_LEG_C", legacy="Chart_MoistContSoilDepth")
    assert [t.get_text() for t in fig.legends[0].get_texts()] == ["FYM", "ML"]
    assert [line.get_label() for line in fig.axes[0].lines if not line.get_label().startswith("_")] == ["ML"]
    grat = pl.DataFrame({"GEOL_LEG_C": ["FYM", "MS", "MS"], "LEGEND": ["FYM#1", "MS#2", "MS#2"],
                         "GRAT_SIZE": [0.063, 0.063, 2.0], "GRAT_PERP": [None, 10.0, 90.0]})
    assert [t.get_text() for t in grain_size(grat).legends[0].get_texts()] == ["FYM", "MS"]


def test_fixed_axis_limits_like_legacy():
    # legacy Chart_MoistContSoilDepth: x axis fixed at max 50 %; a point beyond it is hidden, as in Excel,
    # but stays in its series
    from plottool.figures.excel import chart_format
    from plottool.figures.scatter import category_scatter
    df = pl.DataFrame({"LNMC_MC": [12.0, 50.0, 600.0], "Depth": [1.0, 2.0, 3.0], "GEOL_LEG_C": ["ML"] * 3})
    fig = category_scatter(df, x="LNMC_MC", y="Depth", category="GEOL_LEG_C", legacy="Chart_MoistContSoilDepth")
    ax = fig.axes[0]
    assert max(ax.get_xlim()) == chart_format("Chart_MoistContSoilDepth")["x_axis"]["max"] == 50
    line = next(line for line in ax.lines if line.get_label() == "ML")
    assert list(line.get_xdata()) == [12.0, 50.0, 600.0]
    assert [bool(m) for m in line.get_markevery()] == [True, True, False]  # on the limit: drawn


def test_slicing_has_no_float_leftovers():
    # (0.55 - 0.5) / 0.05 is 1.0000000000000009 in floating point: still one slice, as in the legacy macro
    df = pl.DataFrame({"WETH_TOP": [0.5, 3.0], "WETH_BASE": [0.55, 3.2]})
    sliced = ds.slice_intervals(df, "WETH_TOP", "WETH_BASE")
    assert sliced.height == 1 + 4
    assert (sliced["WETH_BASE"] - sliced["WETH_TOP"] > 1e-9).all()
