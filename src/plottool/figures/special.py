"""Figures that are not plain category scatters, with the axes, titles and colours of their legacy
Excel charts (figures/excel.py) in the tool's own look: grain size curves (PSD_Chart) and the
weathering (induration) charts (Tables_Rock Chart 5/6/14/15/16/17).
"""

import numpy as np
import polars as pl
from matplotlib.figure import Figure
from matplotlib.lines import Line2D

from . import styles
from .excel import ExcelChart
from .language import Lang

LABELS = {"H0": "Core Loss"}  # the legacy pivots call class 0 "Core Loss"
RANGE_FILL = "#d9d9d9"


def grain_size(
    df: pl.DataFrame,
    *,
    legacy: str = "PSD_Chart",
    axes: dict | None = None,
    lang: Lang = "en",
    ranges: bool = False,
    **_unused,
) -> Figure:
    """One curve per sample (LEGEND = geology#sample), line style per geology code (legacy tblPSD),
    the fraction table under the curves (decorations of the legacy chart), one legend entry per code
    with a curve drawn. ranges: instead of the curves, one grey band per code from its lowest to its
    highest curve, edged in the code's line style (code_range)."""
    chart = ExcelChart(legacy, width_cm=24.0, height_cm=12.0, axes=axes, lang=lang)  # 2:1, as the legacy chart
    data = df.drop_nulls(["GRAT_SIZE", "GRAT_PERP"]).filter(pl.col("GRAT_SIZE") > 0).sort("LEGEND", "GRAT_SIZE")
    codes = styles.order_categories("GEOL_LEG_C", data["GEOL_LEG_C"].unique().to_list())
    looks = styles.psd_styles(codes)
    chart.setup_axes(data["GRAT_SIZE"].to_list(), data["GRAT_PERP"].to_list())
    chart.decorations()
    if ranges:
        for code in codes:
            s = looks[code]
            sizes, lo, hi = code_range(data.filter(pl.col("GEOL_LEG_C") == code))
            chart.ax.fill_between(sizes, lo, hi, color=RANGE_FILL, alpha=0.5, linewidth=0, zorder=2.5)
            for edge in (lo, hi):
                chart.ax.plot(
                    sizes, edge, color=s.colour, linestyle=s.linestyle, linewidth=s.width, dash_capstyle=s.cap, zorder=3
                )
    else:
        for part in data.partition_by("LEGEND", maintain_order=True):
            s = looks[part["GEOL_LEG_C"][0]]
            chart.ax.plot(
                part["GRAT_SIZE"].to_numpy(),
                part["GRAT_PERP"].to_numpy(),
                color=s.colour,
                linestyle=s.linestyle,
                linewidth=s.width,
                dash_capstyle=s.cap,
                zorder=3,
            )
    handles = [
        Line2D(
            [],
            [],
            color=looks[c].colour,
            linestyle=looks[c].linestyle,
            linewidth=looks[c].width,
            dash_capstyle=looks[c].cap,
        )
        for c in codes
    ]
    chart.legend(handles, codes)
    if not data.height:
        chart.ax.text(
            0.5, 0.55, chart.text("No data for the current selection"), transform=chart.ax.transAxes, ha="center"
        )
    return chart.fig


def code_range(data: pl.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The lowest and highest % passing of the curves of one code, at every sieve size of any of them.
    Each curve is interpolated linearly in log size (as drawn on the log axis), and counts only between
    its own smallest and largest sieve, never extrapolated."""
    sizes = np.unique(data["GRAT_SIZE"].to_numpy())
    lo, hi = np.full(sizes.shape, np.inf), np.full(sizes.shape, -np.inf)
    for part in data.partition_by("LEGEND"):
        x, y = part["GRAT_SIZE"].to_numpy(), part["GRAT_PERP"].to_numpy()
        inside = (sizes >= x.min()) & (sizes <= x.max())
        v = np.interp(np.log10(sizes[inside]), np.log10(x), y)
        lo[inside], hi[inside] = np.minimum(lo[inside], v), np.maximum(hi[inside], v)
    return sizes, lo, hi


def thickness_share(df: pl.DataFrame, cls: str, by: list[str] | None = None) -> pl.DataFrame:
    """% of logged thickness in each class (overall, or within each group of `by`)."""
    by = by or []
    totals = df.group_by([*by, cls]).agg(pl.col("Layer_Thickness").sum().alias("thickness"))
    return totals.with_columns(
        (100 * pl.col("thickness") / pl.col("thickness").sum().over(by or pl.lit(1))).alias("percent")
    )


def units_in(df: pl.DataFrame) -> list[str]:
    """Geology units in a weathering dataset, as the legacy chart titles list them."""
    return sorted(u for u in df["GEOL_LEG_C"].unique().to_list() if u and u != "NA")


def class_distribution(
    df: pl.DataFrame,
    *,
    cls: str,
    classes: list[str],
    legacy: str,
    unit: str | None = None,
    lang: Lang = "en",
    **_unused,
) -> Figure:
    """Column chart: % of logged thickness per class (Chart 6 / 16), or for one geology unit
    (Chart 5 / 15, unit=...). Titled like the legacy pivot chart: 'Induration Distribution - BZ / CR'."""
    if unit is not None:
        df = df.filter(pl.col("GEOL_LEG_C") == unit)
    chart = ExcelChart(legacy, height_cm=9.0, lang=lang)
    chart.title = chart.text("Induration Distribution - ") + (unit if unit is not None else " / ".join(units_in(df)))
    share = thickness_share(df, cls) if df.height else pl.DataFrame({cls: [], "percent": []})
    lookup = dict(zip(share[cls].to_list(), share["percent"].to_list()))
    present = [c for c in classes if c in lookup]  # the pivot only has columns for classes in the data
    values = [lookup[c] for c in present]
    chart.setup_categories([chart.text(LABELS.get(c, c)) for c in present], values or [0.0], bars_horizontal=False)
    colour = (chart.fmt.get("bars") or [{"colour": "#4472C4"}])[0]["colour"]
    width = 1 / (1 + (chart.fmt.get("gap_width") or 150) / 100)
    chart.ax.bar(np.arange(len(present)), values, width=width, color=colour, zorder=3)
    return chart.fig


def class_vs_level(
    df: pl.DataFrame, *, cls: str, classes: list[str], legacy: str, lang: Lang = "en", **_unused
) -> Figure:
    """100 % stacked horizontal bars: class distribution per 1 m level band (legacy Level_ID, the
    level rounded down), lowest band at the bottom, no gaps (Chart 14 / 17)."""
    chart = ExcelChart(legacy, height_cm=14.0, lang=lang)
    data = df.with_columns(pl.col("Level").floor().cast(pl.Int64).alias("band"))
    share = thickness_share(data, cls, ["band"]) if data.height else pl.DataFrame({"band": [], cls: [], "percent": []})
    bands = sorted(share["band"].unique().to_list())
    present = [c for c in classes if c in set(share[cls].to_list())]
    colours = {b["name"]: b["colour"] for b in chart.fmt.get("bars") or []}
    labels = [chart.text(LABELS.get(c, c)) for c in present]
    chart.setup_categories([str(b) for b in bands], [], bars_horizontal=True, stacked100=True)
    left = np.zeros(len(bands))
    handles = []
    width = 1 / (1 + (chart.fmt.get("gap_width") or 0) / 100)
    lookup = {(b, c): p for b, c, p in zip(share["band"].to_list(), share[cls].to_list(), share["percent"].to_list())}
    for c, label in zip(present, labels):
        vals = np.array([lookup.get((b, c), 0.0) / 100 for b in bands])
        bar = chart.ax.barh(
            np.arange(len(bands)), vals, height=width, left=left, color=colours.get(c), zorder=3, label=label
        )
        left += vals
        handles.append(bar.patches[0] if bar.patches else bar)
    chart.legend(handles, labels, title=chart.text("Class"))
    return chart.fig
