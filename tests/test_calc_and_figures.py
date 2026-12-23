"""Tests for the legacy calculation rules (see docs/legacy/rules.md) and the figures."""

import polars as pl
import pytest

from plottool import report
from plottool.calc import datasets as ds
from plottool.export import to_bytes
from plottool.figures import catalog
from plottool.figures.language import text
from plottool.figures.style import dk_number
from plottool.figures.styles import soil_types
from plottool.tables import stats

GEOL = pl.DataFrame(
    {
        "LOCA_ID": ["B1", "B1", "B1", "B2"],
        "GEOL_TOP": [0.0, 2.0, 2.5, 0.0],
        "GEOL_BASE": [2.0, 2.5, 6.0, 3.0],
        "GEOL_LEG_C": ["ML", "FLINT", "BZ", "PS"],
    }
)


@pytest.mark.parametrize(
    "value, decimals, expected",
    [
        (0.25, None, "0,25"),
        (0.1 + 0.2, None, "0,3"),
        (1234.5, 1, "1.234,5"),
        (-3.0, 0, "−3"),
    ],
)
def test_dk_number(value, decimals, expected):
    assert dk_number(value, decimals) == expected


@pytest.mark.parametrize(
    "code, expected",
    [
        ("ML", ["cohesive", "water"]),
        ("DI", ["cohesive", "water"]),
        ("FYL", ["cohesive", "water"]),
        ("GL", ["cohesive", "water"]),
        ("TL1", ["cohesive", "water"]),
        ("MS", ["frictional", "water"]),
        ("MG2", ["frictional", "water"]),
        ("DG2", ["frictional"]),
        ("DS", ["frictional"]),
        ("FYS", ["frictional"]),
        ("GS", ["frictional", "water"]),
        ("MST", ["frictional"]),
        ("PT", ["water"]),
        ("MUL", ["water"]),
        ("FYMS", ["water"]),
        ("FYGY", ["water"]),
        ("FYSL", []),
        ("FBE", []),
        ("KGR", ["rock", "water"]),
        ("KFL", ["rock"]),
        ("KT", ["rock"]),
        ("BZ", []),
    ],
)
def test_soil_types(code, expected):
    assert soil_types(code) == expected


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
    geol = pl.DataFrame(
        {
            "LOCA_ID": ["B1"] * 4 + ["B2"] * 2,
            "GEOL_TOP": [0.0, 1.0, 2.0, 3.0, 0.0, 1.0],
            "GEOL_GEOL": ["FLINT", "FLINT", "PS", "FLINT", "BZ", "PS"],
        }
    )
    out = ds.fix_flint(geol, "FLINT")
    assert out["GEOL_GEOL"].to_list() == ["FLINT (PS)", "FLINT (PS)", "PS", "FLINT", "BZ", "PS"]


def test_level_category():
    df = pl.DataFrame({"Level": [7.0, 6.0, 5.0, 4.0, 2.0, -10.0]})
    out = df.select(ds.level_category(pl.col("Level"), [6, 4, 2]))
    assert out.to_series().to_list() == ["> 6", "6 to 4", "6 to 4", "4 to 2", "< 2", "< 2"]  # legacy: hi >= level > lo


def test_core_loss_and_slices():
    weth = pl.DataFrame(
        {"LOCA_ID": ["B1", "B1"], "WETH_TOP": [0.0, 1.0], "WETH_BASE": [0.5, 1.12], "WETH_WETH": [3, 4]}
    )
    cl = ds.with_core_loss(weth)
    assert cl["WETH_WETH"].to_list() == [3, 0, 4]  # gap 0.5-1.0 is core loss
    sliced = ds.slice_intervals(cl, "WETH_TOP", "WETH_BASE")
    thickness = (sliced["WETH_BASE"] - sliced["WETH_TOP"]).sum()
    assert sliced.height == 10 + 10 + 3 and thickness == pytest.approx(1.12)
    touching = pl.DataFrame(
        {"LOCA_ID": ["B1", "B1"], "WETH_TOP": [0.0, 0.5], "WETH_BASE": [0.5, 1.0], "WETH_WETH": [3, 4]}
    )
    assert ds.with_core_loss(touching)["WETH_WETH"].to_list() == [3, 4]  # no gap, no core loss


def test_stacked_datasets(conn):
    raw = report.load(conn, "DEMO-001")
    data = report.calculate(raw)
    assert data["RUCS_YNG"].height == 2 * raw["RUCS"].height
    assert set(data["RDEN_DEN"]["TYPE"]) == {"Bulk", "Dry"}
    first = data["RUCS_YNG"].row(0, named=True)
    assert first["LEGEND"] == f"{first['WETH_GEOL']} - {first['TYPE']}"
    assert (data["LNMC"]["Level"] == data["LNMC"]["Elevation"] - data["LNMC"]["Depth"]).all()


def test_whole_weathering_intervals_with_core_loss(conn):
    raw = report.load(conn, "DEMO-001")
    data = report.calculate(raw)
    whole = data["WETH_CL_WHOLE"]
    # every logged interval once, plus one row per core loss gap (not the 5 cm slices of WETH_CL)
    assert whole.height == data["WETH"].height + (whole["WETH_WETH_C"] == "H0").sum()
    assert whole.height < data["WETH_CL"].height
    row = whole.row(0, named=True)
    assert row["Level_Mid"] == pytest.approx(row["Elevation"] - (row["Depth"] + row["WETH_BASE"]) / 2)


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
    assert (row["Mean [%]"], row["St. Dev [%]"], row["P5 [%]"], row["P40 [%]"], row["P95 [%]"]) == (
        15.0,
        4.2,
        12.3,
        14.4,
        17.6,
    )
    one = stats.stats_table(pl.DataFrame({"GEOL_LEG_C": ["PL"], "v": [14.85]}), "v", ["GEOL_LEG_C"], unit="%")
    assert one["Mean [%]"][0] == 14.9  # Excel rounds the half up, also for 14.85 (14.8499... in binary)


def test_bulk_density_table():
    spec = stats.BY_ID["t_rden_bden"]
    data = {"RDEN": pl.DataFrame({"GEOL_LEG_C": ["K", "K", "K", "GS"], "RDEN_BDEN": [2.0, 2.2, None, 2.5]})}
    raw = {"GEOL": pl.DataFrame({"GEOL_LEG": ["GS", "K"], "GEOL_TOP": [1.0, 5.0]})}
    df = stats.build_table(spec, data, raw)
    assert df.columns == [
        "Geo. unit",
        "No. Tests",
        "Min [g/cm^3]",
        "Max [g/cm^3]",
        "Average [g/cm^3]",
        "St. dev [g/cm^3]",
    ]
    assert df.rows() == [("GS", 1, 2.5, 2.5, 2.5, None), ("K", 2, 2.0, 2.2, 2.1, 0.14)]


def test_ucs_table_unit_follows_the_data():
    spec = stats.BY_ID["t_ucs"]
    raw = {"GEOL": pl.DataFrame({"GEOL_LEG": ["GS", "K"], "GEOL_TOP": [1.0, 5.0]})}

    def table(ucs_mpa):
        data = {"RUCS_WETH": pl.DataFrame({"GEOL_LEG_C": ["K", "K", "K", "GS"], "RUCS_UCS": ucs_mpa})}
        return stats.build_table(spec, data, raw)

    hard = table([1.2, 2.5, None, 0.8])  # median 1.2 MPa
    assert hard.columns == ["Geo. unit", "No. Tests", "Min [MPa]", "Max [MPa]", "Average [MPa]", "St. dev [MPa]"]
    assert hard.rows() == [("GS", 1, 0.8, 0.8, 0.8, None), ("K", 2, 1.2, 2.5, 1.9, 0.9)]

    soft = table([0.5, 0.75, None, 0.25])  # median 0.5 MPa
    assert soft.columns == ["Geo. unit", "No. Tests", "Min [kPa]", "Max [kPa]", "Average [kPa]", "St. dev [kPa]"]
    assert soft.rows() == [("GS", 1, 250.0, 250.0, 250.0, None), ("K", 2, 500.0, 750.0, 625.0, 177.0)]


def test_table_row_order_like_legacy():
    # legacy dimGEOL: units by average top depth in GEOL; other pivots: alphabetical, NA last
    geol = pl.DataFrame(
        {"GEOL_LEG": ["FYL", "PS", "PL", "PS", "KSK1", "BZ", "BZ"], "GEOL_TOP": [0.0, 1.0, 1.5, 1.2, 3.0, 2.0, 9.0]}
    )
    assert stats.geology_by_depth(geol) == ["FYL", "PS", "PL", "KSK1", "BZ"]
    df = pl.DataFrame({"GEOL_LEG_C": ["BZ", "NA", "KSK1", "PL"], "v": [1.0, 2.0, 3.0, 4.0]})
    by_depth = stats.stats_table(df, "v", ["GEOL_LEG_C"], depth_order=stats.geology_by_depth(geol))
    assert by_depth["Geology"].to_list() == ["PL", "KSK1", "BZ", "NA"]
    assert stats.stats_table(df, "v", ["GEOL_LEG_C"])["Geology"].to_list() == ["BZ", "KSK1", "PL", "NA"]
    bands = pl.DataFrame(
        {"LVL_CAT": ["0 to −2", "> 6", "6 to 4", "< −6", "2 to 0"], "GEOL_LEG_C": ["ML"] * 5, "v": [1.0] * 5}
    )
    assert stats.stats_table(bands, "v", ["LVL_CAT", "GEOL_LEG_C"])["Level band"].to_list() == [
        "> 6",
        "6 to 4",
        "2 to 0",
        "0 to −2",
        "< −6",
    ]


@pytest.mark.parametrize(
    "value, decimals, expected",
    [
        (14.85, 1, 14.9),
        (-14.85, 1, -14.9),
        (0.285, 2, 0.29),
        (2.675, 2, 2.68),
        (-0.5, 0, -1.0),
        (5701.4999999999945, 0, 5701.0),
        (0.0, 1, 0.0),
        (1234.5, 3, 1234.5),
        (0.004, 2, 0.0),
        (99.95, 1, 100.0),
    ],
)
def test_excel_round(value, decimals, expected):
    # halves away from zero, also where the binary value is just below the half (0.285 is 0.28499...),
    # but on 15 significant digits, as Excel shows the number (5701.49999999999 is not a half)
    assert pl.select(stats.excel_round(pl.lit(value), decimals)).item() == expected


def test_rounding_is_per_measure():
    # legacy: SPT N to 1 decimal, RQD % to 0 (other % to 1)
    assert stats.BY_ID["t_ispt"].params["decimals"] == 1
    assert stats.BY_ID["t_rqd"].params["decimals"] == 0
    row = stats.stats_table(
        pl.DataFrame({"GEOL_LEG_C": ["BZ"] * 2, "v": [54.0, 56.8]}), "v", ["GEOL_LEG_C"], unit="%", decimals=0
    ).row(0, named=True)
    assert row["Mean [%]"] == 55.0


def test_filters_follow_legacy_rules(conn):
    data = report.calculate(report.load(conn, "DEMO-001"))
    f = report.apply_filters(data, geology=["BZ"], weathering=["H2"])
    assert set(f["RUCS_WETH"]["WETH_WETH_C"]) == {"H2"}
    assert f["LNMC"].height == 0  # soil: geology filter applies
    assert f["WETH"].height == data["WETH"].height  # 'Other' datasets ignore both
    only_weathering = report.apply_filters(data, weathering=["H2"])
    assert only_weathering["LNMC"].height == data["LNMC"].height  # soil ignores the weathering filter
    assert set(only_weathering["RUCS_WETH"]["WETH_WETH_C"]) == {"H2"}


def test_thickness_table_skips_units_without_thickness():
    df = pl.DataFrame(
        {"GEOL_LEG_C": ["BZ", "CR", "PS"], "WETH_WETH_C": ["H1", "H2", "H3"], "Layer_Thickness": [1.0, 0.0, 3.0]}
    )
    out = stats.thickness_table(df, "WETH_WETH_C", ["H1", "H2", "H3"])
    assert out["Geology"].to_list() == ["All", "BZ", "PS"]
    assert out["Thickness (m)"].to_list() == [4.0, 1.0, 3.0]


def test_points_table():
    loca = pl.DataFrame(
        {
            "LOCA_ID": ["B2", "B1"],
            "LOCA_LOCX": [1.0, 2.0],
            "LOCA_LOCY": [3.0, 4.0],
            "LOCA_LOCZ": [5.0, 6.0],
            "LOCA_FDEP": [7.0, 8.0],
        }
    )
    geol = pl.DataFrame(
        {
            "LOCA_ID": ["B1", "B1", "B1", "B2"],
            "GEOL_TOP": [0.0, 2.0, 5.0, 1.0],
            "GEOL_BASE": [2.0, 5.0, 6.0, 4.0],
            "GEOL_LEG": ["ML", "BZ", "BZ", "ML"],
        }
    )
    out = stats.points_table(loca, geol, geology=["BZ"])
    assert out.rows() == [("B1", 2.0, 4.0, 6.0, 8.0, 2.0, 6.0, 4.0), ("B2", 1.0, 3.0, 5.0, 7.0, None, None, None)]
    assert stats.points_table(loca, geol)["Thickness (m)"].to_list() == [6.0, 3.0]


def test_averages_ignore_classes_without_thickness():
    # CR: the class with tests (H3) has no logged thickness, the class with thickness (H2) no tests;
    # PS: no logged thickness at all
    weth = pl.DataFrame(
        {
            "GEOL_LEG_C": ["BZ", "BZ", "CR", "CR", "PS"],
            "WETH_WETH_C": ["H2", "H3", "H2", "H3", "H2"],
            "Layer_Thickness": [2.0, 0.0, 1.0, 0.0, 0.0],
        }
    )
    tests = pl.DataFrame(
        {
            "GEOL_LEG_C": ["BZ", "BZ", "CR", "PS"],
            "WETH_WETH_C": ["H2", "H3", "H3", "H2"],
            "RTEN_TENS": [2.0, 4.0, 3.0, 1.0],
            "RUCS_UCS": [20.0, 40.0, 30.0, 10.0],
            "RUCS_E50": [2000.0, 4000.0, 3000.0, 1000.0],
        }
    )
    yng = pl.concat([tests.with_columns(pl.lit(t).alias("TYPE")) for t in ("End plates", "Strain gauges")])
    out = stats.averages_table({"WETH": weth, "RTEN": tests, "RUCS_WETH": tests, "RUCS_YNG": yng})
    assert out.rows() == [("BZ", 2.0, 20.0, 2000.0, 2000.0)]


def test_catalog_matches_legacy():
    ids = [f.id for f in catalog.FIGURES]
    assert len(ids) == len(set(ids)) == 46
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


def test_legend_has_only_categories_with_points():
    from plottool.figures.scatter import category_scatter
    from plottool.figures.special import grain_size

    df = pl.DataFrame({"LNMC_MC": [12.0, None], "Depth": [1.0, 2.0], "GEOL_LEG_C": ["ML", "FYM"]})
    fig = category_scatter(
        df,
        x="LNMC_MC",
        y="Depth",
        category="GEOL_LEG_C",
        legacy="Chart_MoistContSoilDepth",
        background=pl.DataFrame({"LNMC_MC": [12.0], "Depth": [1.0]}),
    )
    assert [t.get_text() for t in fig.legends[0].get_texts()] == ["Background", "ML"]
    assert [line.get_label() for line in fig.axes[0].lines if not line.get_label().startswith("_")] == [
        "Background",
        "ML",
    ]
    # plasticity chart, fixed limits: a category with its only point hidden outside them is left out too
    pla = pl.DataFrame(
        {"LLPL_LL": [40.0, 300.0, 50.0], "LLPL_PI": [20.0, 20.0, 25.0], "GEOL_LEG_C": ["ML", "FYM", "MS"]}
    )
    fig = category_scatter(pla, x="LLPL_LL", y="LLPL_PI", category="GEOL_LEG_C", legacy="PLA_Chart1")
    assert sorted(t.get_text() for t in fig.legends[0].get_texts()) == ["ML", "MS"]
    grat = pl.DataFrame(
        {
            "GEOL_LEG_C": ["FYM", "MS", "MS", "ML"],
            "LEGEND": ["FYM#1", "MS#2", "MS#2", "ML#3"],
            "GRAT_SIZE": [0.063, 0.063, 2.0, 0.063],
            "GRAT_PERP": [None, 10.0, 90.0, 50.0],
        }
    )
    assert sorted(t.get_text() for t in grain_size(grat).legends[0].get_texts()) == ["ML", "MS"]


def test_grain_size_range_per_code():
    from plottool.figures.special import code_range, grain_size

    # two curves: the second has no sieve at 0.01 or 10, so it only counts from 0.1 to 1 (never extrapolated)
    df = pl.DataFrame(
        {
            "LEGEND": ["ML#1"] * 4 + ["ML#2"] * 2,
            "GEOL_LEG_C": ["ML"] * 6,
            "GRAT_SIZE": [0.01, 0.1, 1.0, 10.0, 0.1, 1.0],
            "GRAT_PERP": [10.0, 30.0, 60.0, 90.0, 50.0, 70.0],
        }
    )
    sizes, lo, hi = code_range(df.sort("LEGEND", "GRAT_SIZE"))
    assert sizes.tolist() == [0.01, 0.1, 1.0, 10.0]
    assert lo.tolist() == [10.0, 30.0, 60.0, 90.0]
    assert hi.tolist() == [10.0, 50.0, 70.0, 90.0]
    fig = grain_size(df, ranges=True)
    assert len(fig.axes[0].collections) >= 1  # the band
    assert [t.get_text() for t in fig.legends[0].get_texts()] == ["ML"]


def test_ranges_only_for_grain_size(conn):
    data = report.calculate(report.load(conn, "DEMO-001"))
    jobs = report.figure_jobs(data, ["psd", "plasticity"], ranges=True)
    assert {job.name: job.kwargs.get("ranges", False) for job in jobs} == {"psd": True, "plasticity": False}


def test_fixed_axis_limits_only_on_classification_charts():
    # legacy PLA_Chart1: x axis fixed at 0..100; a point beyond it is hidden, as in Excel, but stays in its series
    from plottool.figures.excel import FIXED_LIMITS, chart_format
    from plottool.figures.scatter import category_scatter

    df = pl.DataFrame({"LLPL_LL": [12.0, 100.0, 600.0], "LLPL_PI": [5.0, 10.0, 20.0], "GEOL_LEG_C": ["ML"] * 3})
    fig = category_scatter(df, x="LLPL_LL", y="LLPL_PI", category="GEOL_LEG_C", legacy="PLA_Chart1")
    ax = fig.axes[0]
    assert ax.get_xlim() == (0, 100) and ax.get_ylim() == (0, 60)
    line = next(line for line in ax.lines if line.get_label() == "ML")
    assert list(line.get_xdata()) == [12.0, 100.0, 600.0]
    assert [bool(m) for m in line.get_markevery()] == [True, True, False]  # on the limit: drawn
    assert chart_format("PSD_Chart")["y_axis"]["min"] == -30
    # the other figures scale to their data: legacy Chart_MoistContSoilDepth had a fixed max of 50 %
    assert {"PSD_Chart", "PLA_Chart1"} == FIXED_LIMITS
    for f in catalog.FIGURES:
        if f.legacy not in FIXED_LIMITS:
            for axis in ("x_axis", "y_axis"):
                assert not {"min", "max", "major_unit"} & set(chart_format(f.legacy)[axis]), (f.id, axis)
    df = pl.DataFrame({"LNMC_MC": [12.0, 600.0], "Depth": [1.0, 3.0], "GEOL_LEG_C": ["ML"] * 2})
    fig = category_scatter(df, x="LNMC_MC", y="Depth", category="GEOL_LEG_C", legacy="Chart_MoistContSoilDepth")
    assert max(fig.axes[0].get_xlim()) >= 600


def test_slicing_has_no_float_leftovers():
    # (0.55 - 0.5) / 0.05 is 1.0000000000000009 in floating point: still one slice, as in the legacy macro
    df = pl.DataFrame({"WETH_TOP": [0.5, 3.0], "WETH_BASE": [0.55, 3.2]})
    sliced = ds.slice_intervals(df, "WETH_TOP", "WETH_BASE")
    assert sliced.height == 1 + 4
    assert (sliced["WETH_BASE"] - sliced["WETH_TOP"] > 1e-9).all()


def test_every_figure_has_its_legacy_chart():
    from plottool.figures.excel import formats

    assert [f.id for f in catalog.FIGURES if f.legacy not in formats()["charts"]] == []


def test_log_axes_as_legacy():
    # written out here, not read from chart_formats.json, so a wrong rebuild of that file is caught
    from plottool.figures.excel import chart_format

    log = {
        (f.legacy, axis)
        for f in catalog.FIGURES
        for axis in ("x_axis", "y_axis")
        if chart_format(f.legacy)[axis].get("log")
    }
    assert log == {
        ("PSD_Chart", "x_axis"),
        ("Chart_YngVsAxial_EndPlates", "x_axis"),
        ("Chart_YngVsAxial_Strain", "x_axis"),
        ("Chart_YngVsAxial_EndPlatesStrain", "x_axis"),
        ("Chart_USCvsBulkDen", "y_axis"),
        ("Chart_USCvsMoisCont", "y_axis"),
        ("Chart_BrazileVsMoisCont", "y_axis"),
        ("Chart_BrazileVsBulkDens", "y_axis"),
    }


def test_own_axes_replace_the_legacy_ones():
    from plottool.figures.excel import chart_format, with_axes

    legacy = chart_format("PLA_Chart1")["x_axis"]  # fixed 0..100
    assert with_axes(chart_format("PLA_Chart1"), None)["x_axis"] == legacy
    mine = with_axes(chart_format("PLA_Chart1"), {"x_axis": {"max": "auto"}})["x_axis"]
    assert "max" not in mine and "major_unit" not in mine and mine.get("min") == legacy.get("min")
    assert with_axes(chart_format("PLA_Chart1"), {"x_axis": {"max": 80}})["x_axis"]["max"] == 80
    # another scale: the legacy limits were for the old one
    log = with_axes(chart_format("PLA_Chart1"), {"x_axis": {"log": True}})["x_axis"]
    assert log["log"] and "min" not in log and "max" not in log
    assert chart_format("PLA_Chart1")["x_axis"] == legacy  # the legacy format is untouched


@pytest.mark.parametrize(
    "axes",
    [
        {"x_axis": {"min": 10, "max": 5}},
        {"x_axis": {"min": 0, "log": True}},
        {"x_axis": {"max": "big"}},
        {"x_axis": {"max": True}},
        {"x_axis": {"max": float("nan")}},
        {"z_axis": {"max": 1}},
        {"x_axis": {"ticks": 1}},
        {"x_axis": 5},
        [1, 2],
        {"title": None},
        {"y_axis": {"title": 3}},
        {"x_axis": {"step": 0}},
        {"x_axis": {"step": "big"}},
        {"x_axis": {"step": 5, "log": True}},
    ],
)
def test_own_axes_that_cant_be_drawn_are_refused(axes):
    from plottool.figures.excel import chart_format, with_axes

    with pytest.raises(ValueError):
        with_axes(chart_format("Chart_MoistContSoilDepth"), axes)


def test_figure_with_own_axes():
    from plottool.figures.scatter import category_scatter

    df = pl.DataFrame({"LLPL_LL": [12.0, 50.0, 600.0], "LLPL_PI": [1.0, 2.0, 3.0], "GEOL_LEG_C": ["ML"] * 3})
    fig = category_scatter(
        df,
        x="LLPL_LL",
        y="LLPL_PI",
        category="GEOL_LEG_C",
        legacy="PLA_Chart1",
        axes={"x_axis": {"max": "auto"}, "y_axis": {"min": 0.5, "max": 2.5}},
    )
    ax = fig.axes[0]
    assert max(ax.get_xlim()) >= 600  # the point the legacy max of 100 hides is shown
    assert ax.get_ylim() == (0.5, 2.5)
    df = pl.DataFrame({"LNMC_MC": [12.0, 50.0], "Depth": [1.0, 2.0], "GEOL_LEG_C": ["ML"] * 2})
    fig = category_scatter(
        df,
        x="LNMC_MC",
        y="Depth",
        category="GEOL_LEG_C",
        legacy="Chart_MoistContSoilDepth",
        axes={"y_axis": {"min": 0.5, "max": 2.5}},
    )
    assert fig.axes[0].get_ylim() == (2.5, 0.5)  # the depth axis stays reversed
    df = pl.DataFrame({"LNMC_MC": [12.0, 50.0], "Depth": [1.0, 9.0], "GEOL_LEG_C": ["ML"] * 2})
    ax = category_scatter(
        df,
        x="LNMC_MC",
        y="Depth",
        category="GEOL_LEG_C",
        legacy="Chart_MoistContSoilDepth",
        axes={"x_axis": {"step": 20}, "y_axis": {"step": 0.001}},
    ).axes[0]
    assert list(ax.get_xticks()) == [0, 20, 40, 60]
    assert len(ax.get_yticks()) < 20  # a step far too small for the range: matplotlib's ticks instead


@pytest.mark.parametrize("lang", ["en", "da"])
def test_class_scatter_one_point_per_interval(lang):
    from plottool.figures.scatter import JITTER, class_scatter

    classes = ["H0", "H1", "H2", "H3", "H4", "H5"]
    df = pl.DataFrame(
        {
            "WETH_WETH_C": ["H2", "H2", "H4", "H0"],
            "Level_Mid": [-1.0, -2.5, -4.0, -6.0],
            "GEOL_LEG_C": ["CL", "CL", "CL", "CL"],
        }
    )
    draw = dict(x="WETH_WETH_C", y="Level_Mid", category="GEOL_LEG_C", classes=classes)
    ax = class_scatter(df, **draw, legacy="Chart_WETH_InduLevel", lang=lang).axes[0]
    (line,) = [line for line in ax.lines if line.get_label() == "CL"]
    xs = line.get_xdata()
    # each point beside its class, spread out so points at the same level don't hide each other
    assert all(abs(x - c) <= JITTER for x, c in zip(xs, [3, 3, 5, 1]))
    assert xs[0] != xs[1] and list(line.get_ydata()) == [-1.0, -2.5, -4.0, -6.0]
    again = class_scatter(df, **draw, legacy="Chart_WETH_InduLevel", lang=lang).axes[0]
    assert list(next(ln for ln in again.lines if ln.get_label() == "CL").get_xdata()) == list(xs)  # every time
    # every class has its tick, also those without points; H0 is core loss, as in the bar charts
    assert ax.get_xlim() == (0.5, 6.5)
    labels = [ax.xaxis.get_major_formatter()(t, None) for t in ax.get_xticks()]
    assert labels == [{"en": "Core Loss", "da": "Kernetab"}[lang], "H1", "H2", "H3", "H4", "H5"]
    # the user's own x limits win
    ax = class_scatter(df, **draw, legacy="Chart_WETH_InduLevel", axes={"x_axis": {"min": 1.5}}).axes[0]
    assert ax.get_xlim()[0] == 1.5


def test_figure_without_legend():
    from plottool.figures.excel import chart_format, with_axes
    from plottool.figures.scatter import category_scatter

    df = pl.DataFrame({"LLPL_LL": [12.0, 50.0], "LLPL_PI": [1.0, 2.0], "GEOL_LEG_C": ["ML", "CL"]})
    draw = dict(x="LLPL_LL", y="LLPL_PI", category="GEOL_LEG_C", legacy="PLA_Chart1")
    assert category_scatter(df, **draw).legends
    assert not category_scatter(df, **draw, axes={"legend": False}).legends
    with pytest.raises(ValueError):
        with_axes(chart_format("PLA_Chart1"), {"legend": "no"})


@pytest.mark.parametrize("lang", ["en", "da"])
def test_figure_with_own_titles(lang):
    from plottool.figures.scatter import category_scatter

    df = pl.DataFrame({"LLPL_LL": [12.0, 50.0], "LLPL_PI": [1.0, 2.0], "GEOL_LEG_C": ["ML"] * 2})
    ax = category_scatter(
        df,
        x="LLPL_LL",
        y="LLPL_PI",
        category="GEOL_LEG_C",
        legacy="PLA_Chart1",
        lang=lang,
        axes={"title": "My chart", "x_axis": {"title": "LL"}, "y_axis": {"max": 80}},
    ).axes[0]
    assert (ax.get_title(), ax.get_xlabel()) == ("My chart", "LL")  # as typed, in either language
    assert ax.get_ylabel() == text("Plasticity Index [%]", lang)  # the legacy one where none is set
    ax = category_scatter(
        df,
        x="LLPL_LL",
        y="LLPL_PI",
        category="GEOL_LEG_C",
        legacy="PLA_Chart1",
        lang=lang,
        axes={"title": "", "x_axis": {"title": " "}},
    ).axes[0]
    assert (ax.get_title(), ax.get_xlabel()) == ("", "")  # "" removes the title


def test_figure_jobs_with_own_axes(conn):
    data = report.calculate(report.load(conn, "DEMO-001"))
    jobs = {
        j.name: j
        for j in report.figure_jobs(
            data, ["ucs_bden", "weth_dist"], axes={"ucs_bden": {"y_axis": {"min": 1}}, "gone": {}}
        )
    }
    assert jobs["ucs_bden"].kwargs["axes"] == {"y_axis": {"min": 1}} and "axes" not in jobs["weth_dist"].kwargs
    report.render(jobs["ucs_bden"], ("svg",))
    report.set_axes(jobs["ucs_bden"], None)
    assert "axes" not in jobs["ucs_bden"].kwargs
    with pytest.raises(ValueError, match="weth_dist"):  # a bar chart: no axes to set
        report.figure_jobs(data, ["weth_dist"], axes={"weth_dist": {"y_axis": {"max": 50}}})
    with pytest.raises(ValueError, match="ucs_bden"):
        report.figure_jobs(data, ["ucs_bden"], axes={"ucs_bden": {"y_axis": {"min": -1}}})


def test_every_figure_text_has_a_danish_version():
    from plottool.figures import language
    from plottool.figures.excel import chart_format

    texts = set()
    for f in catalog.FIGURES:
        fmt = chart_format(f.legacy)
        drawn = [fmt["x_axis"], fmt["y_axis"]] + ([fmt] if f.kind != "class_distribution" else [])
        texts |= {part["title"]["text"] for part in drawn if part.get("title")}  # the bar charts make their titles
        texts |= {d["text"] for d in fmt.get("decorations", []) if d["kind"] == "text" and f.kind != "plasticity"}
    assert [t for t in texts if language.ENGLISH.get(t, t) not in language.DANISH] == []


@pytest.mark.parametrize(
    ("figure", "english", "danish"),
    [
        (
            "vane_level",
            ["Vane test results", "Undisturbed Vane Shear Strength (kPa)", "Level (m DVR90)"],
            ["Vingeforsøg", "Vingestyrke (kPa)", "Kote (m DVR90)"],
        ),
        (
            "vane_depth",
            ["Vane test results", "Undisturbed Vane Shear Strength (kPa)", "Depth (m b.g.)"],
            ["Vingeforsøg", "Vingestyrke (kPa)", "Dybde (m u.t.)"],
        ),
        (
            "soil_mc_level",
            ["Moisture content of soil", "Moisture content (%)", "Level (m DVR90)"],
            ["Vandindhold", "Vandindhold (%)", "Kote (m DVR90)"],
        ),
        (
            "soil_mc_depth",
            ["Moisture content of soil", "Moisture content (%)", "Depth (m b.g.)"],
            ["Vandindhold", "Vandindhold (%)", "Dybde (m u.t.)"],
        ),
        (
            "rden_bden_level",
            ["Bulk Density of Rock (RDEN)", "Bulk density (g/cm3)", "Level (m DVR90)"],
            ["Rumdensitet af bjergart (RDEN)", "Rumdensitet (g/cm3)", "Kote (m DVR90)"],
        ),
    ],
)
def test_level_and_depth_charts_in_english_and_danish(conn, figure, english, danish):
    # the legacy level charts of these two are Danish and their depth charts English
    data = report.calculate(report.load(conn, "DEMO-001"))
    job = report.figure_jobs(data, [figure])[0]
    for lang, expected in (("en", english), ("da", danish)):
        ax = job.make(job.df, **job.kwargs, lang=lang).axes[0]
        assert [ax.get_title(), ax.get_xlabel(), ax.get_ylabel()] == expected


def test_a_single_legend_entry_still_gets_a_legend(conn):
    data = report.calculate(report.load(conn, "DEMO-001"))
    code = data["IVAN"].drop_nulls("IVAN_IVAN").filter(pl.col("GEOL_LEG_C") != "NA")["GEOL_LEG_C"][0]
    job = report.figure_jobs(report.apply_filters(data, geology=[code]), ["vane_level"])[0]
    fig = job.make(job.df, **job.kwargs)
    assert [t.get_text() for legend in fig.legends for t in legend.get_texts()] == [code]


def test_a_single_point_gets_usable_axes(conn):
    data = report.calculate(report.load(conn, "DEMO-001"))
    job = report.figure_jobs(data, ["spt_level"])[0]
    one = job.df.drop_nulls(["ISPT_NVAL", "Level"]).head(1)
    ax = job.make(one, **job.kwargs).axes[0]
    for (lo, hi), value in ((ax.get_xlim(), one["ISPT_NVAL"][0]), (sorted(ax.get_ylim()), one["Level"][0])):
        assert hi - lo >= 1 and lo < value < hi  # not a zero-width axis around the point
    assert ax.yaxis.get_label_position() == "left"
