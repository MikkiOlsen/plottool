"""Colours and symbols per category, from config/styles.json.

styles.json was converted from the legacy tool's Settings sheet, with every colour read from
Excel itself (Range.Interior.Color, exactly what the legacy VBA used), so the figures match
the old charts exactly. The rules below copy the legacy VBA (modCategorize, fncFindColor):

- series are ordered alphabetically by category value (the legacy table sort);
- grain size curves without a style row are grey RGB(180,180,180), solid, 1 pt.

Not copied: the legacy tool draws every category without a style row as the same black square,
so those series can't be told apart; here they take matplotlib's default colours instead.
"""

import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from matplotlib import colormaps, colors

CONFIG = Path(__file__).resolve().parent.parent / "config" / "styles.json"
STYLED_CATEGORIES = ("WETH_GEOL", "GEOL_LEG_C", "LEGEND")
# matplotlib's default colour cycle, for categories without a style row
UNSTYLED_COLOURS = [colors.to_hex(c).upper() for c in colormaps["tab10"].colors]


@dataclass(frozen=True)
class MarkerStyle:
    fill: str
    edge: str
    marker: str
    size: float


@dataclass(frozen=True)
class LineStyle:
    colour: str
    dashes: tuple | None  # in units of line width, like Excel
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
    """Style per value, in the order given. Values without a style row take the next colour of
    matplotlib's default cycle, as a circle of the usual size."""
    table = config().get(category, {}) if category in STYLED_CATEGORIES else {}
    out = {}
    unstyled = 0
    for v in values:
        s = table.get(v)
        if s:
            out[v] = MarkerStyle(s["fill"], s["edge"], s["marker"], s["size"])
        else:
            colour = UNSTYLED_COLOURS[unstyled % len(UNSTYLED_COLOURS)]
            out[v] = MarkerStyle(colour, colour, "o", 6)
            unstyled += 1
    return out


def _soil_named(*endings):
    """Soil (not the Kalk group, not topsoil) whose name in the Settings sheet ends in one of these
    words ("Moræneler", "Fyld, sand"; not "Muld, ler")."""

    def rule(code, s):
        name = s["name"].strip().lower()
        return s.get("group") != "Kalk" and "muld" not in name and name.endswith(endings)

    return rule


_cohesive = _soil_named("ler", "silt")
_frictional = _soil_named("sand", "grus", "sten")

# Codes without a meaningful water content: hard surfacing, core loss, flint, industrial fill, stones
NO_WATER_CONTENT = {"FBE", "FA", "FBT", "KT", "KFL", "KFK", "KFB", "KFS", "KFOV", "FYFA", "FYSL", "MST"}


# Sands with enough clay to hold their water: greensand
CLAYEY_SANDS = {"GS"}


def _has_water_content(code, s):
    """Not a clean sand or gravel: those drain while sampled. Till sand and gravel keep their clay
    matrix, so they stay, as do the clayey sands."""
    till = s.get("group", "").startswith("Moræne")
    clean = _frictional(code, s) and not till and code not in CLAYEY_SANDS
    return code not in NO_WATER_CONTENT and not clean


# The geology presets in the filter: id -> (label, rule on a code's Settings row). A code can be
# in any number of presets.
SOIL_TYPES = {
    "cohesive": ("Cohesive", _cohesive),
    "frictional": ("Frictional", _frictional),
    "rock": ("Limestone", lambda code, s: s.get("group") == "Kalk"),
    "water": ("Water", _has_water_content),
}


def soil_types(code: str) -> list[str]:
    """The presets a geology code is in. Unknown codes are in none. Sub-layers ("TL1", named
    "Øvre") are in their parent code's presets ("TL")."""
    table = config()["GEOL_LEG_C"]
    parent = code.rstrip("0123456789")
    key = parent if parent in table else code
    if key not in table:
        return []
    return [t for t, (_, rule) in SOIL_TYPES.items() if rule(key, table[key])]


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
