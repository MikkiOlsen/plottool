"""Colours and symbols per category, from config/styles.json.

styles.json was converted from the legacy tool's Settings sheet, with every colour read from
Excel itself (Range.Interior.Color, exactly what the legacy VBA used), so the figures match
the old charts exactly. The rules below copy the legacy VBA (modCategorize, fncFindColor):

- series are ordered alphabetically by category value (the legacy table sort);
- a category without a style row gets a black square, size 15 (size 10 for other category
  types), unless styles.json sets "unstyled": "palette";
- grain size curves without a style row are grey RGB(180,180,180), solid, 1 pt.
"""

import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path

CONFIG = Path(__file__).resolve().parent.parent / "config" / "styles.json"
STYLED_CATEGORIES = ("WETH_GEOL", "GEOL_LEG_C", "LEGEND")

# Optional alternative for unstyled categories: validated categorical order (dataviz reference
# palette), with marker shape as a second cue. Used only when styles.json says "unstyled": "palette".
PALETTE = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
PALETTE_MARKERS = ["s", "o", "^", "D", "v", "P"]

# Weathering / induration classes (new charts, no legacy colours): one hue light -> dark,
# core loss as neutral grey
H_CLASS_COLOURS = {"H0": "#c3c2b7", "H1": "#86b6ef", "H2": "#5598e7", "H3": "#2a78d6",
                   "H4": "#1c5cab", "H5": "#104281", "NA": "#e1e0d9"}


@dataclass(frozen=True)
class MarkerStyle:
    fill: str
    edge: str
    marker: str
    size: float


@dataclass(frozen=True)
class LineStyle:
    colour: str
    dashes: tuple | None   # in units of line width, like Excel
    cap: str
    width: float

    @property
    def linestyle(self):
        return "-" if self.dashes is None else (0, self.dashes)


@cache
def config() -> dict:
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def order_categories(category: str, values) -> list[str]:
    """Alphabetical, case-insensitive, like the legacy Excel table sort."""
    return sorted((v for v in values if v is not None), key=lambda v: (str(v).lower(), str(v)))


def _unstyled(category: str, index: int) -> MarkerStyle:
    if config().get("unstyled") == "palette":
        colour = PALETTE[index % len(PALETTE)]
        return MarkerStyle(colour, colour, PALETTE_MARKERS[(index // len(PALETTE)) % len(PALETTE_MARKERS)], 6)
    return MarkerStyle("#000000", "#000000", "s", 15 if category in STYLED_CATEGORIES else 10)


def marker_styles(category: str, values: list[str]) -> dict[str, MarkerStyle]:
    """Style per value, in the order given."""
    table = config().get(category, {}) if category in STYLED_CATEGORIES else {}
    out, n_unstyled = {}, 0
    for v in values:
        s = table.get(v)
        if s:
            out[v] = MarkerStyle(s["fill"], s["edge"], s["marker"], s["size"])
        else:
            out[v] = _unstyled(category, n_unstyled)
            n_unstyled += 1
    return out


def psd_styles(codes: list[str]) -> dict[str, LineStyle]:
    table = config()["PSD"]
    out = {}
    for code in codes:
        s = table.get(code)
        if s:
            dashes = tuple(s["dashes"]) if s["dashes"] else None
            out[code] = LineStyle(s["colour"], dashes, s["cap"], s["width"])
        else:
            out[code] = LineStyle("#B4B4B4", None, "butt", 1.0)
    return out
