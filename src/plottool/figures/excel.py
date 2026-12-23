"""The content of the legacy Excel charts, in this tool's own look (figures/style.py).

From config/chart_formats.json, which was read from the legacy workbook itself
(tools/legacy/legacy_chart_format.py, tools/legacy/build_chart_formats.py), each figure takes what its legacy
chart shows: the axes (limits, major unit, log, reversed, which side they sit on, number
format), the chart and axis titles, and the fixed decorations (plasticity chart zones and lines,
the fraction table under the grain size curves). Markers and colours come from styles.json.
Fonts, gridlines, sizes and the legend are the tool's own.

Only the classification charts (FIXED_LIMITS: grain size, plasticity) keep the legacy chart's fixed
axis limits, also where they hide points, as in Excel, unless the user sets the axes of a figure
themselves (with_axes). The other figures scale to their data: matplotlib chooses the scale
(axis_scale), its own tick steps, with the limits rounded out to the nearest tick.
"""

import json
import math
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import numpy as np
from matplotlib import rc_context
from matplotlib.ticker import FixedLocator, FuncFormatter, LogLocator, MaxNLocator, MultipleLocator, NullFormatter

from . import style
from .language import Lang, text

CONFIG = Path(__file__).resolve().parent.parent / "config" / "chart_formats.json"
STEPS = [1, 2, 2.5, 5, 10]  # matplotlib's default tick steps
MAX_TICKS = 100  # more ticks than this from the user's step: matplotlib's choice instead
LEGEND_MARKER_MAX = 6  # pt: legend symbols no bigger than this
# classification charts, whose fixed scale is part of the chart: the only ones keeping the legacy limits
FIXED_LIMITS = {"PSD_Chart", "PLA_Chart1"}


@cache
def formats() -> dict:
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def chart_format(legacy_name: str) -> dict:
    """The legacy chart's format; its fixed axis limits only for the charts in FIXED_LIMITS, the
    others scale to their data (matplotlib's choice, axis_scale)."""
    fmt = formats()["charts"][legacy_name]
    if legacy_name in FIXED_LIMITS:
        return fmt
    fmt = dict(fmt)
    for key in ("x_axis", "y_axis"):
        if fmt.get(key):  # the legacy tick step was made for the legacy range
            fmt[key] = {k: v for k, v in fmt[key].items() if k not in ("min", "max", "major_unit")}
    return fmt


# ---------------------------------------------------------------- the user's own axes


def with_axes(fmt: dict, axes: dict | None) -> dict:
    """The chart format with the user's axis settings in place of the legacy ones.

    axes: {"title": str, "legend": bool, "x_axis" / "y_axis": {"min": ..., "max": ..., "step": ..., "log": bool,
    "title": str}}, each key optional; "legend": False draws the figure without its legend. A limit or
    tick step is a number, or "auto" to let the data decide; a key left out keeps the legacy setting. A
    title is the user's own text in place of the legacy one (in every language), or "" for none. A limit
    set by the user also drops the legacy tick step (made for the legacy range), and changing the scale
    (log / linear) drops the legacy limits too. Raises ValueError for settings that can't be drawn."""
    if not axes:
        return fmt
    if not isinstance(axes, dict):
        raise ValueError(f"axis settings must be a dict, not {axes!r}")
    fmt = dict(fmt)
    for key, user in axes.items():
        if key == "title":
            _set_title(fmt, user)
            continue
        if key == "legend":
            if not isinstance(user, bool):
                raise ValueError(f"the legend setting must be true or false, not {user!r}")
            fmt["show_legend"] = user  # not the legacy "legend" (its box and font), which some charts lack
            continue
        if (
            key not in ("x_axis", "y_axis")
            or not isinstance(user, dict)
            or not set(user) <= {"min", "max", "step", "log", "title"}
        ):
            raise ValueError(f"unknown axis setting: {key}: {user!r}")
        axis = dict(fmt[key])
        if "title" in user:
            _set_title(axis, user["title"])
        if "log" in user and bool(user["log"]) != bool(axis.get("log")):
            for k in ("min", "max", "major_unit"):
                axis.pop(k, None)
            axis["log"] = bool(user["log"])
        for k in ("min", "max"):
            if k not in user:
                continue
            axis.pop("major_unit", None)
            if user[k] == "auto":
                axis.pop(k, None)
            elif isinstance(user[k], int | float) and not isinstance(user[k], bool) and math.isfinite(user[k]):
                axis[k] = float(user[k])
            else:
                raise ValueError(f"axis {k} must be a number or 'auto', not {user[k]!r}")
        if "step" in user:
            step = user["step"]
            if step == "auto":
                axis.pop("major_unit", None)
            elif isinstance(step, int | float) and not isinstance(step, bool) and math.isfinite(step) and step > 0:
                if axis.get("log"):
                    raise ValueError("a log axis has a tick at each power of 10, so it takes no step")
                axis["major_unit"] = float(step)
            else:
                raise ValueError(f"the tick step must be a number above 0 or 'auto', not {step!r}")
        lo, hi = axis.get("min"), axis.get("max")
        if lo is not None and hi is not None and lo >= hi:
            raise ValueError("the axis minimum must be below its maximum")
        if axis.get("log") and any(v is not None and v <= 0 for v in (lo, hi)):
            raise ValueError("a log axis needs limits above 0")
        fmt[key] = axis
    return fmt


def _set_title(part: dict, user):
    """The user's title on the chart or an axis (`part`, a copy of its format); "" removes it."""
    if not isinstance(user, str):
        raise ValueError(f"a title must be some text, not {user!r}")
    part["title"] = {**(part.get("title") or {}), "text": user.strip()} if user.strip() else None


def excel_number(v: float, number_format: str = "General") -> str:
    """The legacy charts' number formats, with Danish separators."""
    if number_format == "0%":
        return f"{round(v * 100):d} %"
    if number_format in ("0", "#.##0_ ;[White]-#.##0"):
        if number_format.startswith("#") and v < 0:
            return ""  # [White]: negative labels are invisible (under the PSD fraction table)
        return style.dk_number(round(v), 0)
    return style.dk_number(v)


# ---------------------------------------------------------------- axis limits


@dataclass
class Scale:
    lo: float
    hi: float
    log: bool
    ticks: list[float]  # major ticks


def axis_scale(values, axis_fmt: dict, axis) -> Scale:
    """Limits and major ticks of `axis`: the legacy chart's fixed min / max / major unit where it has
    them, otherwise matplotlib's choice (log axes: whole decades).

    Fixed limits are always kept, also where they cut data off: Excel hides the points outside them
    (the scatter charts do too, figures/scatter.py). Where only one limit is fixed, the other is chosen
    from the points inside it."""
    fixed_lo, fixed_hi = axis_fmt.get("min"), axis_fmt.get("max")
    vals = [
        float(v)
        for v in values
        if v is not None
        and not math.isnan(v)
        and (fixed_lo is None or v >= fixed_lo)
        and (fixed_hi is None or v <= fixed_hi)
    ]
    if axis_fmt.get("log"):
        vals = [v for v in vals if v > 0] or [1.0]
        lo = fixed_lo or 10 ** math.floor(math.log10(min(vals)))
        hi = fixed_hi or 10 ** math.ceil(math.log10(max(vals)))
        hi = hi if hi > lo else lo * 10
        ticks, v = [], lo
        while v <= hi * 1.0001:
            ticks.append(v)
            v *= 10
        return Scale(lo, hi, True, ticks)
    unit = axis_fmt.get("major_unit")
    if unit and vals:  # a step far too small for the range
        span = (fixed_hi if fixed_hi is not None else max(vals)) - (fixed_lo if fixed_lo is not None else min(vals))
        unit = None if span / unit > MAX_TICKS else unit
    locator = MultipleLocator(unit) if unit else MaxNLocator(nbins="auto", steps=STEPS)
    locator.set_axis(axis)  # nbins="auto": as many ticks as the axis length has room for
    if vals:
        dmin, dmax = min(vals), max(vals)
        if dmin == dmax:  # one value (e.g. a single point): matplotlib would only widen it by ~1e-11
            pad = max(1.0, abs(dmin) * 0.1) if abs(dmin) >= 1 else abs(dmin) * 0.1 or 1.0
            dmin, dmax = dmin - pad, dmax + pad
    else:  # nothing inside the fixed limits
        dmin = fixed_lo if fixed_lo is not None else (fixed_hi - 1 if fixed_hi is not None else 0.0)
        dmax = fixed_hi if fixed_hi is not None else dmin + 1
    with rc_context({"axes.autolimit_mode": "round_numbers"}):  # limits on a tick
        lo, hi = locator.view_limits(dmin, dmax)
    lo = fixed_lo if fixed_lo is not None else lo
    hi = fixed_hi if fixed_hi is not None else hi
    if hi <= lo:  # a fixed limit at the edge of the data
        hi, lo = (lo + 1, lo) if fixed_lo is not None else (hi, hi - 1)
    eps = 1e-9 * (hi - lo)
    ticks = [round(t, 10) for t in locator.tick_values(lo, hi) if lo - eps <= t <= hi + eps]
    return Scale(lo, hi, False, ticks)


def _crossing(scale: Scale, crosses: str, crosses_at, reversed_: bool) -> tuple[float, str]:
    """Where an axis sits on the other axis: a value, and 'low' / 'high' (an edge) or 'inside'."""
    if crosses == "max":
        v = scale.hi
    elif crosses == "min":
        v = scale.lo
    elif crosses == "value" and crosses_at is not None:
        v = min(max(crosses_at, scale.lo), scale.hi)
    else:
        v = 0.0 if (scale.lo <= 0 <= scale.hi and not scale.log) else scale.lo
    if math.isclose(v, scale.hi):
        return v, "low" if reversed_ else "high"
    if math.isclose(v, scale.lo):
        return v, "high" if reversed_ else "low"
    return v, "inside"


# ---------------------------------------------------------------- figure


class ExcelChart:
    """A figure with the axes, titles and decorations of the legacy chart `legacy_name`, and the
    user's own axis settings where there are any (with_axes), with its texts in `lang`
    (figures/language.py)."""

    def __init__(
        self,
        legacy_name: str,
        width_cm: float = style.TEXT_WIDTH_CM,
        height_cm: float = 12.0,
        axes: dict | None = None,
        lang: Lang = "en",
    ):
        self.fmt = with_axes(chart_format(legacy_name), axes)
        self.fig, self.ax = style.new_figure(width_cm, height_cm)
        self.lang = lang
        title = (self.fmt.get("title") or {}).get("text")
        self.title = title and self.text(title)

    def text(self, s: str) -> str:
        return text(s, self.lang)

    def setup_axes(self, xvalues, yvalues):
        xf, yf = self.fmt["x_axis"], self.fmt["y_axis"]
        self.xscale = axis_scale(xvalues, xf, self.ax.xaxis)
        self.yscale = axis_scale(yvalues, yf, self.ax.yaxis)
        self._value_axis(self.ax.xaxis, xf, self.xscale, horizontal=True)
        self._value_axis(self.ax.yaxis, yf, self.yscale, horizontal=False)
        # each axis sits where the other one says it crosses (level/depth charts: x axis at the top)
        self._place(
            self.ax.xaxis,
            *_crossing(self.yscale, yf.get("crosses", "auto"), yf.get("crosses_at"), yf.get("reversed", False)),
            horizontal=True,
        )
        self._place(
            self.ax.yaxis,
            *_crossing(self.xscale, xf.get("crosses", "auto"), xf.get("crosses_at"), xf.get("reversed", False)),
            horizontal=False,
        )
        self._titles(xf, yf)

    def inside(self, xs, ys) -> np.ndarray:
        """Which points lie within the axis limits (Excel draws only those)."""
        xs, ys = np.asarray(xs, dtype=float), np.asarray(ys, dtype=float)
        eps = lambda s: 1e-9 * (s.hi - s.lo)  # noqa: E731
        return (
            (xs >= self.xscale.lo - eps(self.xscale))
            & (xs <= self.xscale.hi + eps(self.xscale))
            & (ys >= self.yscale.lo - eps(self.yscale))
            & (ys <= self.yscale.hi + eps(self.yscale))
        )

    def _value_axis(self, axis, f: dict, scale: Scale, horizontal: bool):
        ax = self.ax
        limits = (scale.hi, scale.lo) if f.get("reversed") else (scale.lo, scale.hi)
        if horizontal:
            ax.set_xscale("log" if scale.log else "linear")
            ax.set_xlim(*limits)
        else:
            ax.set_yscale("log" if scale.log else "linear")
            ax.set_ylim(*limits)
        nf = f.get("number_format", "General")
        ticks = scale.ticks
        if nf.startswith("#") and "[White]" in nf:  # hidden negative labels: no gridlines there either
            ticks = [t for t in ticks if t >= 0]
        axis.set_major_locator(FixedLocator(ticks))
        if scale.log:  # gridlines at 2..9 too: a decade alone is too coarse to read a value off
            axis.set_minor_locator(LogLocator(base=10, subs=range(2, 10)))
            self.ax.grid(
                True,
                which="minor",
                axis="x" if horizontal else "y",
                color=style.GRID_MINOR,
                linewidth=style.RC["grid.linewidth"] * 0.7,
            )
        axis.set_minor_formatter(NullFormatter())
        axis.set_major_formatter(FuncFormatter(lambda v, _p: excel_number(v, nf)))

    def _place(self, axis, value: float, side: str, horizontal: bool):
        ax = self.ax
        if horizontal:
            if side == "high":
                axis.set_label_position("top")
                axis.tick_top()
            elif side == "inside":  # e.g. the PSD: the x axis at 0 %, above the fraction table
                ax.spines["bottom"].set_position(("data", value))
                axis.set_label_coords(0.5, -0.03)  # the axis title stays under the plot, as in Excel
                axis.label.set_verticalalignment("top")
                # the y axis title centred on the part above the x axis, not on the table below it
                at = ax.transAxes.inverted().transform(ax.transData.transform((ax.get_xlim()[0], value)))[1]
                ax.yaxis.label.set_y((at + 1) / 2)
                # the vertical gridlines only above the x axis, not through the fraction table below it
                top = max(ax.get_ylim())
                if self.xscale.log:
                    ax.vlines(
                        axis.get_minorticklocs(),
                        value,
                        top,
                        colors=style.GRID_MINOR,
                        linewidth=style.RC["grid.linewidth"] * 0.7,
                        zorder=0.5,
                    )
                ax.vlines(
                    axis.get_majorticklocs(),
                    value,
                    top,
                    colors=style.GRID,
                    linewidth=style.RC["grid.linewidth"],
                    zorder=0.5,
                )
                axis.grid(False, which="both")
        else:
            if side == "high":
                axis.set_label_position("right")
                axis.tick_right()
            elif side == "inside":
                ax.spines["left"].set_position(("data", value))

    def _titles(self, xf: dict, yf: dict):
        if self.title:
            self.ax.set_title(self.title, pad=22 if self.ax.xaxis.get_label_position() == "top" else 6)
        if xf.get("title"):
            self.ax.set_xlabel(self.text(xf["title"]["text"]))
        if yf.get("title"):
            self.ax.set_ylabel(self.text(yf["title"]["text"]))

    def setup_categories(self, categories: list[str], values, bars_horizontal: bool, stacked100: bool = False):
        """Column chart (bars_horizontal=False) or bar chart. Excel's x axis is the category axis and
        its y axis the value axis, whichever way they run; the first category is nearest the origin."""
        cf, vf = self.fmt["x_axis"], self.fmt["y_axis"]
        value_axis, cat_axis = (self.ax.xaxis, self.ax.yaxis) if bars_horizontal else (self.ax.yaxis, self.ax.xaxis)
        # bars start at 0, so the value axis always includes it
        vs = (
            Scale(0.0, 1.0, False, [i / 5 for i in range(6)])
            if stacked100
            else axis_scale([0.0, *values], vf, value_axis)
        )
        self._value_axis(value_axis, vf, vs, horizontal=bars_horizontal)
        n = max(len(categories), 1)
        (self.ax.set_ylim if bars_horizontal else self.ax.set_xlim)(-0.5, n - 0.5)
        cat_axis.set_major_locator(FixedLocator(range(len(categories))))
        cat_axis.set_major_formatter(
            FuncFormatter(lambda v, _p: categories[round(v)] if 0 <= round(v) < len(categories) else "")
        )
        cat_axis.grid(False)
        if self.title:
            self.ax.set_title(self.title)
        for f, axis in ((cf, cat_axis), (vf, value_axis)):
            if f.get("title"):
                (self.ax.set_ylabel if axis is self.ax.yaxis else self.ax.set_xlabel)(self.text(f["title"]["text"]))

    def legend(self, handles: list, labels: list[str], title: str | None = None):
        if handles and self.fmt.get("show_legend", True):  # also a single entry: it names what is plotted
            for h in handles:  # big data markers would run together in the legend
                if hasattr(h, "get_markersize") and h.get_markersize() > LEGEND_MARKER_MAX:
                    h.set_markersize(LEGEND_MARKER_MAX)
            self.fig.legend(handles, labels, loc="outside right center", title=title)

    def decorations(self):
        """The fixed lines, areas and labels of the legacy chart (its Keep_ series)."""
        ax = self.ax
        for d in self.fmt.get("decorations", []):
            if d["kind"] == "area":
                continue  # Excel's white box hiding its gridlines under the PSD table: _place stops them at the axis
            if d["kind"] == "line":
                xs = [v if v is not None else math.nan for v in d["x"]]
                ys = [v if v is not None else math.nan for v in d["y"]]
                ax.plot(
                    xs,
                    ys,
                    color=d["colour"],
                    linewidth=d["width"],
                    zorder=2,
                    linestyle=(0, d["dashes"]) if d["dashes"] else "-",
                    solid_capstyle="butt",
                )
            elif d["kind"] == "text":
                ax.text(
                    d["x"],
                    d["y"],
                    self.text(d["text"]),
                    ha="center",
                    va="center",
                    zorder=4,
                    fontsize=style.RC["font.size"] * d["font"]["size"] / 9,
                    color=d["font"]["colour"],
                    fontweight="bold" if d["font"].get("bold") else "normal",
                )
