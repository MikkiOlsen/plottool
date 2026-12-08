"""The content of the legacy Excel charts, in this tool's own look (figures/style.py).

From config/chart_formats.json, which was read from the legacy workbook itself
(tools/legacy_chart_format.py, tools/build_chart_formats.py), each figure takes what its legacy
chart shows: the axes (limits, major unit, log, reversed, which side they sit on, number
format), the chart and axis titles, and the fixed decorations (plasticity chart zones and lines,
the fraction table under the grain size curves). Markers and colours come from styles.json.
Fonts, gridlines, sizes and the legend are the tool's own.

Axis limits Excel chooses by itself are reproduced by excel_limits, a rule fitted to 724 axes
from 11 runs of the legacy tool: all log axes and 95 % of the linear ones identical, the rest
one major unit off (Excel measures its own label text).
"""

import json
import math
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from matplotlib.backends.backend_agg import RendererAgg
from matplotlib.font_manager import FontProperties, fontManager
from matplotlib.ticker import FixedLocator, FuncFormatter, LogLocator, NullFormatter

from . import style

CONFIG = Path(__file__).resolve().parent.parent / "config" / "chart_formats.json"
NICE = sorted({m * 10**e for e in range(-6, 9) for m in (1, 2, 5)})
X_LABEL_GAP = 19.0     # pt between horizontal tick labels Excel insists on (fitted)
Y_MAX_INTERVALS = 10   # vertical axes: at most this many major intervals (fitted)
LEGEND_MARKER_MAX = 6  # pt: legend symbols no bigger than this
_RENDERER = RendererAgg(10, 10, 72)  # 72 dpi: text sizes in points
# the legacy charts' tick labels: Calibri 9 pt (or Carlito, its metric twin, on Linux)
_EXCEL_TICK_FONT = FontProperties(size=9, family=[f for f in ("Calibri", "Carlito") if f in {
    font.name for font in fontManager.ttflist}] + ["DejaVu Sans"])


@cache
def formats() -> dict:
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def chart_format(legacy_name: str) -> dict:
    return formats()["charts"][legacy_name]


def _excel_label_width(text: str) -> float:
    """Width of a tick label in the legacy chart: used only to choose the axis limits as Excel does."""
    return _RENDERER.get_text_width_height_descent(text, _EXCEL_TICK_FONT, ismath=False)[0]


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
    unit: float | None  # major unit (None on a log axis)
    log: bool

    def ticks(self) -> list[float]:
        if self.log:
            out, v = [], self.lo
            while v <= self.hi * 1.0001:
                out.append(v)
                v *= 10
            return out
        n = round((self.hi - self.lo) / self.unit)
        return [round(self.lo + i * self.unit, 10) for i in range(n + 1)]


def _limits(lo, hi, unit, zero_lo, zero_hi, pad=0.05):
    span = hi - lo
    top = hi if zero_hi else hi + pad * span
    bottom = lo if zero_lo else lo - pad * span
    return (0.0 if zero_lo else math.floor(round(bottom / unit, 9)) * unit,
            0.0 if zero_hi else math.ceil(round(top / unit, 9)) * unit)


def excel_limits(values, axis_fmt: dict, horizontal: bool, length_pt: float, keep_fixed: bool = False) -> Scale:
    """Excel's automatic axis scale, with the legacy chart's fixed min / max / unit where it has them.
    length_pt: the axis length in the legacy chart (Excel fits the tick labels into it).
    keep_fixed: keep fixed limits even if they cut data off (charts drawn up to them)."""
    vals = [float(v) for v in values if v is not None and not math.isnan(v)]
    fixed_lo, fixed_hi = axis_fmt.get("min"), axis_fmt.get("max")
    # a fixed limit that would cut data off is dropped (Excel hides those points; we show them)
    if vals and fixed_lo is not None and min(vals) < fixed_lo and not keep_fixed:
        fixed_lo = None
    if vals and fixed_hi is not None and max(vals) > fixed_hi and not keep_fixed:
        fixed_hi = None
    if axis_fmt.get("log"):
        vals = [v for v in vals if v > 0] or [1.0]
        lo = fixed_lo or 10 ** math.floor(math.log10(min(vals)))
        hi = fixed_hi or 10 ** math.ceil(math.log10(max(vals)))
        return Scale(lo, hi if hi > lo else lo * 10, None, True)
    dmin, dmax = (min(vals), max(vals)) if vals else (0.0, 1.0)
    if dmin == dmax:
        dmin, dmax = (0.0, dmax) if dmax > 0 else ((dmin, 0.0) if dmin < 0 else (0.0, 1.0))
    zero_lo = dmin >= 0 and dmin < 5 / 6 * dmax
    zero_hi = dmax <= 0 and dmax > 5 / 6 * dmin
    lo, hi = (0.0 if zero_lo else dmin), (0.0 if zero_hi else dmax)
    units = [axis_fmt["major_unit"]] if axis_fmt.get("major_unit") else NICE
    for unit in units:
        a, b = _limits(lo, hi, unit, zero_lo, zero_hi)
        a = fixed_lo if fixed_lo is not None else a
        b = fixed_hi if fixed_hi is not None else b
        if b <= a:  # a fixed limit beyond the data: the axis still spans at least one step
            b, a = (a + unit, a) if fixed_lo is not None else (b, b - unit)
        n = round((b - a) / unit)
        if n > 500:
            continue
        if horizontal:
            w = max(_excel_label_width(excel_number(a + i * unit, axis_fmt.get("number_format", "General")))
                    for i in range(n + 1))
            if (n + 1) * (w + X_LABEL_GAP) <= length_pt + w:
                return Scale(a, b, unit, False)
        elif n <= Y_MAX_INTERVALS:
            return Scale(a, b, unit, False)
    return Scale(a, b, units[-1], False)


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
    """A figure with the axes, titles and decorations of the legacy chart `legacy_name`."""

    def __init__(self, legacy_name: str, title: str | None = None, width_cm: float = style.TEXT_WIDTH_CM,
                 height_cm: float = 12.0):
        self.fmt = chart_format(legacy_name)
        self.fig, self.ax = style.new_figure(width_cm, height_cm)
        self.title = title if title is not None else (self.fmt.get("title") or {}).get("text")
        # plasticity zones and the PSD fraction table are drawn up to the fixed limits: keep them
        self.keep_fixed = bool(self.fmt.get("decorations"))

    def _excel_length(self, horizontal: bool) -> float:
        inside = self.fmt["plot_area"]["inside"]
        return inside[2] if horizontal else inside[3]

    def setup_axes(self, xvalues, yvalues):
        xf, yf = self.fmt["x_axis"], self.fmt["y_axis"]
        self.xscale = excel_limits(xvalues, xf, True, self._excel_length(True), self.keep_fixed)
        self.yscale = excel_limits(yvalues, yf, False, self._excel_length(False), self.keep_fixed)
        self._value_axis(self.ax.xaxis, xf, self.xscale, horizontal=True)
        self._value_axis(self.ax.yaxis, yf, self.yscale, horizontal=False)
        # each axis sits where the other one says it crosses (level/depth charts: x axis at the top)
        self._place(self.ax.xaxis, *_crossing(self.yscale, yf.get("crosses", "auto"), yf.get("crosses_at"),
                                              yf.get("reversed", False)), horizontal=True)
        self._place(self.ax.yaxis, *_crossing(self.xscale, xf.get("crosses", "auto"), xf.get("crosses_at"),
                                              xf.get("reversed", False)), horizontal=False)
        self._titles(xf, yf)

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
        ticks = scale.ticks()
        if nf.startswith("#") and "[White]" in nf:  # hidden negative labels: no gridlines there either
            ticks = [t for t in ticks if t >= 0]
        axis.set_major_locator(FixedLocator(ticks))
        if scale.log:
            axis.set_minor_locator(LogLocator(base=10, subs=range(2, 10)))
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
            self.ax.set_xlabel(xf["title"]["text"])
        if yf.get("title"):
            self.ax.set_ylabel(yf["title"]["text"])

    def setup_categories(self, categories: list[str], values, bars_horizontal: bool, stacked100: bool = False):
        """Column chart (bars_horizontal=False) or bar chart. Excel's x axis is the category axis and
        its y axis the value axis, whichever way they run; the first category is nearest the origin."""
        cf, vf = self.fmt["x_axis"], self.fmt["y_axis"]
        vs = Scale(0.0, 1.0, 0.2, False) if stacked100 else excel_limits(
            values, vf, bars_horizontal, self._excel_length(bars_horizontal))
        self.vscale = vs
        value_axis, cat_axis = (self.ax.xaxis, self.ax.yaxis) if bars_horizontal else (self.ax.yaxis, self.ax.xaxis)
        self._value_axis(value_axis, vf, vs, horizontal=bars_horizontal)
        n = max(len(categories), 1)
        (self.ax.set_ylim if bars_horizontal else self.ax.set_xlim)(-0.5, n - 0.5)
        cat_axis.set_major_locator(FixedLocator(range(len(categories))))
        cat_axis.set_major_formatter(FuncFormatter(
            lambda v, _p: categories[int(round(v))] if 0 <= round(v) < len(categories) else ""))
        cat_axis.grid(False)
        if self.title:
            self.ax.set_title(self.title)
        for f, axis in ((cf, cat_axis), (vf, value_axis)):
            if f.get("title"):
                (self.ax.set_ylabel if axis is self.ax.yaxis else self.ax.set_xlabel)(f["title"]["text"])

    def legend(self, handles: list, labels: list[str], title: str | None = None):
        if handles and len(handles) > 1:
            for h in handles:  # big data markers would run together in the legend
                if hasattr(h, "get_markersize") and h.get_markersize() > LEGEND_MARKER_MAX:
                    h.set_markersize(LEGEND_MARKER_MAX)
            self.fig.legend(handles, labels, loc="outside right center", title=title)

    def decorations(self):
        """The fixed lines, areas and labels of the legacy chart (its Keep_ series)."""
        ax = self.ax
        for d in self.fmt.get("decorations", []):
            if d["kind"] == "area":
                continue  # Excel's white box hiding its gridlines under the PSD table: not needed here
            if d["kind"] == "line":
                xs = [v if v is not None else math.nan for v in d["x"]]
                ys = [v if v is not None else math.nan for v in d["y"]]
                ax.plot(xs, ys, color=d["colour"], linewidth=d["width"], zorder=2,
                        linestyle=(0, d["dashes"]) if d["dashes"] else "-", solid_capstyle="butt")
            elif d["kind"] == "text":
                ax.text(d["x"], d["y"], d["text"], ha="center", va="center", zorder=4,
                        fontsize=style.RC["font.size"] * d["font"]["size"] / 9, color=d["font"]["colour"],
                        fontweight="bold" if d["font"].get("bold") else "normal")
