"""Scatter plot with one series per category: the legacy dashboard charts, with their axes,
titles, markers and colours (figures/excel.py, styles.json) in the tool's own look. Also the
plasticity chart, whose zones and lines come from its legacy chart.
"""

import polars as pl
from matplotlib.figure import Figure
from matplotlib.lines import Line2D

from . import styles
from .excel import ExcelChart
from .language import Lang

MARKER_EDGE_WIDTH = 0.75  # Excel's default marker border, in points
# Measured: Excel draws a size-N marker N + 0.17 pt across (line markers N + 0.97 pt);
# matplotlib draws markersize m as SHAPE[m] * m plus the edge width.
SHAPE = {"s": 1.0, "o": 0.99, "D": 1.44, "^": 1.075, "x": 0.98, "+": 0.98, "*": 1.0, "_": 1.0, ".": 1.0}
EXCEL_EXTRA = {"x": 0.97, "+": 0.97}


def marker_size(marker: str, excel_size: float) -> float:
    """matplotlib markersize that draws as large as Excel's marker of size `excel_size`."""
    extent = excel_size + EXCEL_EXTRA.get(marker, 0.17)
    return max(1.0, (extent - MARKER_EDGE_WIDTH) / SHAPE.get(marker, 1.0))


def _numbers(df: pl.DataFrame, col: str, log: bool) -> list[float]:
    """All numbers in a column: Excel scales each axis over its whole range, also the rows
    whose other coordinate is missing."""
    s = df[col].drop_nulls()
    if log:
        s = s.filter(s > 0)
    return s.to_list()


def _legend_title(category: str) -> str | None:
    if category in ("GEOL_LEG_C", "WETH_GEOL"):  # geology legends have no title
        return None
    return "Legend" if category == "LEGEND" else category


def category_scatter(
    df: pl.DataFrame,
    *,
    x: str,
    y: str,
    category: str,
    legacy: str,
    background: pl.DataFrame | None = None,
    axes: dict | None = None,
    lang: Lang = "en",
    **_unused,
) -> Figure:
    chart = ExcelChart(legacy, axes=axes, lang=lang)
    # log axes as in the legacy chart; their values <= 0 can't be drawn
    xlog, ylog = chart.fmt["x_axis"].get("log", False), chart.fmt["y_axis"].get("log", False)
    ax = chart.ax
    cats = styles.order_categories(category, df[category].unique().to_list())
    looks = styles.marker_styles(category, cats)
    chart.setup_axes(_numbers(df, x, xlog), _numbers(df, y, ylog))
    chart.decorations()

    handles, labels = [], []
    if background is not None:  # legacy "Show background data": grey squares behind everything
        bg = background.drop_nulls([x, y])
        if xlog:
            bg = bg.filter(pl.col(x) > 0)
        if ylog:
            bg = bg.filter(pl.col(y) > 0)
        size = marker_size("s", min((looks[c].size for c in cats), default=5))
        kw = dict(linestyle="none", marker="s", markersize=size, color=styles.config()["point_cloud"])
        shown = chart.inside(bg[x], bg[y])
        ax.plot(
            bg[x].to_numpy(),
            bg[y].to_numpy(),
            zorder=2.5,
            label=chart.text("Background"),
            clip_on=False,
            markevery=list(shown),
            **kw,
        )[0].set_in_layout(False)
        if shown.any():
            handles.append(Line2D([], [], **kw))
            labels.append(chart.text("Background"))

    data = df.drop_nulls([x, y])
    if xlog:
        data = data.filter(pl.col(x) > 0)
    if ylog:
        data = data.filter(pl.col(y) > 0)
    parts = data.partition_by(category, as_dict=True)
    for cat in cats:
        s = looks[cat]
        kw = dict(
            linestyle="none",
            marker=s.marker,
            markerfacecolor=s.fill,
            markeredgecolor=s.edge,
            markeredgewidth=MARKER_EDGE_WIDTH,
            markersize=marker_size(s.marker, s.size),
        )
        part = parts.get((cat,))
        if part is None:
            continue
        # as in Excel: points outside the axis limits are hidden (markevery), markers on the edge are
        # drawn whole (clip_on=False); the series keeps all its points, but not in the layout (hidden
        # points far outside would squeeze the plot)
        shown = chart.inside(part[x], part[y])
        ax.plot(
            part[x].to_numpy(), part[y].to_numpy(), zorder=3, label=str(cat), clip_on=False, markevery=list(shown), **kw
        )[0].set_in_layout(False)
        if shown.any():  # in the legend only with a point drawn
            handles.append(Line2D([], [], **kw))
            labels.append(str(cat))
    if not data.height:
        ax.text(
            0.5, 0.5, chart.text("No data for the current selection"), transform=ax.transAxes, ha="center", va="center"
        )
    title = _legend_title(category)
    chart.legend(handles, labels, title=title and chart.text(title))
    return chart.fig
