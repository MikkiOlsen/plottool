"""Colours and symbols per category, from config/styles.json.

styles.json was converted from the legacy tool's Settings sheet, with every colour read from
Excel itself (Range.Interior.Color, exactly what the legacy VBA used), so the figures match
the old charts exactly. The rules below copy the legacy VBA (modCategorize, fncFindColor):

- series are ordered alphabetically by category value (the legacy table sort);
- a category without a style row gets a black square, size 15 (size 10 for other category
  types);
- grain size curves without a style row are grey RGB(180,180,180), solid, 1 pt.
"""

import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path

CONFIG = Path(__file__).resolve().parent.parent / "config" / "styles.json"
STYLED_CATEGORIES = ("WETH_GEOL", "GEOL_LEG_C", "LEGEND")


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


def marker_styles(category: str, values: list[str]) -> dict[str, MarkerStyle]:
    """Style per value, in the order given."""
    table = config().get(category, {}) if category in STYLED_CATEGORIES else {}
    unstyled = MarkerStyle("#000000", "#000000", "s", 15 if category in STYLED_CATEGORIES else 10)
    out = {}
    for v in values:
        s = table.get(v)
        out[v] = MarkerStyle(s["fill"], s["edge"], s["marker"], s["size"]) if s else unstyled
    return out


SOIL_CLASSES = {"cohesive": ("ler", "silt"), "frictional": ("sand", "grus", "sten")}


def soil_class(code: str) -> str | None:
    """"cohesive" (clay, silt) or "frictional" (sand, gravel, stones) from the last word of the
    soil name in the Settings sheet ("Moræneler", "Fyld, sand"); "rock" for the Kalk group; None
    for organic soils, other fill and unknown codes. Sub-layers ("TL1", named "Øvre") take the
    class of their parent code ("TL")."""
    table = config()["GEOL_LEG_C"]
    for key in (code, code.rstrip("0123456789")):
        s = table.get(key)
        if not s:
            continue
        if s.get("group") == "Kalk":
            return "rock"
        name = s["name"].strip().lower()
        for cls, endings in SOIL_CLASSES.items():
            if name.endswith(endings):
                return cls
    return None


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
