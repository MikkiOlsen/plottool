"""Shared look for all figures: fonts, sizes in cm, Danish decimal comma.

Figures are created with matplotlib.figure.Figure directly instead of pyplot.
That avoids pyplot's global state, so figures can't leak memory on the server
and there is no GUI backend to configure.
"""

import matplotlib as mpl
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter, NullFormatter

CM = 1 / 2.54
TEXT_WIDTH_CM = 16.0  # text width in the Word report template

INK = "#0b0b0b"
INK_SECONDARY = "#52514e"
GRID = "#e1e0d9"
AXIS = "#c3c2b7"

RC = {
    "font.family": ["Arial", "DejaVu Sans"],  # Arial if installed, otherwise matplotlib's own font
    "font.size": 8,
    "axes.titlesize": 9,
    "axes.titleweight": "bold",
    "axes.labelsize": 8,
    "axes.labelcolor": INK,
    "axes.edgecolor": AXIS,
    "axes.linewidth": 0.8,
    "axes.grid": True,
    "axes.axisbelow": True,
    "grid.color": GRID,
    "grid.linewidth": 0.6,
    "xtick.color": INK_SECONDARY,
    "ytick.color": INK_SECONDARY,
    "legend.fontsize": 7,
    "legend.frameon": False,
    "lines.linewidth": 1.0,
    "svg.fonttype": "none",      # keep text as text in SVG
    "svg.hashsalt": "plottool",  # identical SVG output for identical input
    "savefig.dpi": 300,
}

mpl.rcParams.update(RC)


def dk_number(x: float, decimals: int | None = None) -> str:
    """Format a number the Danish way: 1.234,5 with decimals given, otherwise 0,25 / 12,5."""
    # without decimals: 6 significant digits, so no float noise such as 0.30000000000000004
    text = f"{x:.6g}" if decimals is None else f"{x:,.{decimals}f}"
    text = text.translate(str.maketrans(",.", ".,"))
    return text.replace("-", "−")  # proper minus sign, as in printed reports


def danish_axes(ax: Axes, x: bool = True, y: bool = True) -> None:
    """Decimal comma on numeric axes; on log axes only the decades are labelled."""
    formatter = FuncFormatter(lambda v, _pos: dk_number(v))
    for axis, scale, use in ((ax.xaxis, ax.get_xscale(), x), (ax.yaxis, ax.get_yscale(), y)):
        if not use:
            continue
        axis.set_major_formatter(formatter)
        if scale == "log":
            axis.set_minor_formatter(NullFormatter())


def new_figure(width_cm: float = TEXT_WIDTH_CM, height_cm: float = 12.0) -> tuple[Figure, Axes]:
    fig = Figure(figsize=(width_cm * CM, height_cm * CM), layout="constrained")
    ax = fig.add_subplot()
    return fig, ax
