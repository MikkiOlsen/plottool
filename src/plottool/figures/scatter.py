"""Scatter plot with one series per category: the legacy dashboard charts, with their axes,
titles, markers and colours (figures/excel.py, styles.json) in the tool's own look. Also the
plasticity chart, whose zones and lines come from its legacy chart.
"""

import numpy as np
import polars as pl
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.ticker import FuncFormatter

from . import styles
from .excel import ExcelChart, chart_format
from .language import Lang, text
from .special import LABELS

MARKER_EDGE_WIDTH = 0.75  # Excel's default marker border, in points
# Measured: Excel draws a size-N marker N + 0.17 pt across (line markers N + 0.97 pt);
# matplotlib draws markersize m as SHAPE[m] * m plus the edge width.
SHAPE = {"s": 1.0, "o": 0.99, "D": 1.44, "^": 1.075, "x": 0.98, "+": 0.98, "*": 1.0, "_": 1.0, ".": 1.0}
EXCEL_EXTRA = {"x": 0.97, "+": 0.97}
JITTER = 0.3  # class_scatter: points spread up to this far either side of their class, so dense ones show
HEIGHT_CM = 12.0  # the width follows the legacy chart's shape (square, plasticity 1.5:1)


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
    width_pt, height_pt = chart_format(legacy)["size_pt"]
    chart = ExcelChart(legacy, width_cm=HEIGHT_CM * width_pt / height_pt, height_cm=HEIGHT_CM, axes=axes, lang=lang)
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


def class_scatter(
    df: pl.DataFrame,
    *,
    x: str,
    classes: list[str],
    background: pl.DataFrame | None = None,
    axes: dict | None = None,
    lang: Lang = "en",
    **kwargs,
) -> Figure:
    """category_scatter with classes on the x axis (e.g. H1-H5): class i at position i + 1, every
    class shown and labelled, whether it has points or not. The points spread sideways at random
    within their class (JITTER), the same way on every drawing. The user's own x-axis settings win."""
    position = {c: float(i) for i, c in enumerate(classes, start=1)}

    def placed(d: pl.DataFrame) -> pl.DataFrame:
        jitter = np.random.default_rng(0).uniform(-JITTER, JITTER, d.height)
        return d.with_columns(
            pl.col(x).replace_strict(position, default=None, return_dtype=pl.Float64) + pl.Series(jitter)
        )

    mine = {"min": 0.5, "max": len(classes) + 0.5, "step": 1}
    user = dict((axes or {}).get("x_axis", {}))
    if user.get("log"):  # a log axis takes no step
        del mine["step"]
    axes = {**(axes or {}), "x_axis": {**mine, **user}}
    fig = category_scatter(
        placed(df),
        x=x,
        background=None if background is None else placed(background),
        axes=axes,
        lang=lang,
        **kwargs,
    )
    labels = [text(LABELS.get(c, c), lang) for c in classes]
    fig.axes[0].xaxis.set_major_formatter(
        FuncFormatter(lambda v, _p: labels[round(v) - 1] if round(v) == v and 1 <= v <= len(labels) else "")
    )
    return fig
