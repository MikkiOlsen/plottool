"""Build src/plottool/config/chart_formats.json from the formatting of the legacy charts.

    uv run python tools/legacy/build_chart_formats.py out/legacy-format/format.json

format.json comes from tools/legacy/legacy_chart_format.py. Kept per chart: the axes (fixed limits,
major unit, log, reversed, where they cross, number format), the titles, the bar colours and
the fixed decorations (Keep_ series). The tool draws these in its own look (figures/excel.py).
"""

import copy
import json
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[2] / "src/plottool/config/chart_formats.json"
EXCEL_DASH = {
    1: None,
    2: [1, 1],
    3: [0.001, 2],
    4: [4, 3],
    5: [4, 3, 1, 3],
    6: [4, 3, 1, 3, 1, 3],
    7: [8, 3],
    8: [8, 3, 1, 3],
    9: [8, 3, 1, 3, 1, 3],
}
OFFICE_PALETTE = ["#4472C4", "#ED7D31", "#A5A5A5", "#FFC000", "#5B9BD5", "#70AD47"]
# Charts the tool has that the legacy workbook has not: name -> (base chart, chart title, x-axis title).
DERIVED = {
    "Chart_RDEN_BulkDensLevel": ("Chart_RDEN_DensRockLevel", "Bulk Density of Rock (RDEN)", "Bulk density (g/cm3)"),
    "Chart_WETH_InduLevel": ("Chart_RDEN_DensRockLevel", "Induration vs. level", "Induration class"),
}
# Typos in the legacy axis titles: (chart, axis) -> the title as it should read.
AXIS_TITLE_FIXES = {("Chart_USCvsBulkDen", "x_axis"): "Bulk Density (Mg/m3)"}
TICK_LABEL_POSITION = {4: "next_to", -4127: "high", -4134: "low", -4142: "none"}


def line(d: dict | None) -> dict | None:
    if not d or d.get("visible") != -1 or d.get("dash") == -2:
        return None
    weight = d.get("weight")
    return {
        "colour": d["colour"],
        "width": weight if isinstance(weight, float) and weight > 0 else 0.75,
        "dashes": EXCEL_DASH.get(d.get("dash")),
    }


def fill(d: dict | None) -> str | None:
    """A fill counts only when it is on and has a real transparency below 1; Excel reports
    'automatic' (no fill) as black with an undefined transparency."""
    if not d or d.get("visible") != -1:
        return None
    t = d.get("transparency")
    if not isinstance(t, float) or not 0 <= t < 1:
        return None
    return d["colour"]


TICK_MARK = {-4142: None, 2: "inside", 3: "outside", 4: "cross"}


def font(d: dict) -> dict:
    return {"family": d["name"], "size": d["size"], "bold": bool(d["bold"]), "colour": d["colour"]}


def axis(a: dict) -> dict:
    if not a:
        return {}
    out = {
        "log": a.get("scale_type") == -4133 or (a.get("scale_type") is None and bool(a.get("log_base"))),
        "reversed": bool(a.get("reversed")),
        "min": None if a.get("min_auto") else a["min"],
        "max": None if a.get("max_auto") else a["max"],
        "major_unit": None if a.get("major_unit_auto") else a["major_unit"],
        "tick_labels": TICK_LABEL_POSITION.get(a.get("tick_label_position"), "next_to"),
        "major_tick": TICK_MARK.get(a.get("major_tick")),
        "minor_tick": TICK_MARK.get(a.get("minor_tick")),
        "minor_unit": a.get("minor_unit"),
        "number_format": a.get("number_format") or "General",
        "tick_font": font(a["tick_font"]) if a.get("tick_font") else None,
        "line": line(a.get("line")),
        "major_grid": line(a.get("major_grid")),
        "minor_grid": line(a.get("minor_grid")),
        "title": {"text": a["title"]["text"], "font": font(a["title"]["font"]), "box": a["title"].get("box")}
        if a.get("title")
        else None,
        # where the OTHER axis crosses this one: auto (at 0, or the minimum), max, min or a value
        "crosses": {-4105: "auto", 2: "max", 4: "min", -4114: "value"}.get(a.get("crosses"), "auto"),
        "crosses_at": a.get("crosses_at"),
    }
    return out


def decorations(series: list[dict]) -> list[dict]:
    """The Keep_ series: fixed lines, filled areas and text labels drawn on the chart."""
    out = []
    for s in series:
        if not (s.get("name") or "").startswith("Keep_") or "x" not in s:
            continue
        x, y = s["x"], s["y"]
        if s["chart_type"] == 76:  # stacked area: a filled band (the white box under the PSD)
            out.append({"kind": "area", "x": x, "y": y, "colour": s["area"]["colour"]})
            continue
        if s.get("labels"):
            for lab in s["labels"]:
                i = lab["point"] - 1
                out.append({"kind": "text", "x": x[i], "y": y[i], "text": lab["text"], "font": font(lab["font"])})
            continue
        ln = line(s["line"])
        if ln:
            out.append({"kind": "line", "x": x, "y": y, **ln})
    return out


def main(first: Path) -> None:
    formats = json.loads(first.read_text(encoding="utf-8"))
    out = {
        "_source": "Formatting of the charts in gINT_Plotting_Tool_v3.11.xlsm, read from Excel by "
        "tools/legacy/legacy_chart_format.py and converted by tools/legacy/build_chart_formats.py.",
        "charts": {},
    }
    for name, c in formats.items():
        entry = {
            "size_pt": c["size_pt"],
            "chart_area": {"fill": fill(c["chart_area"]["fill"]) or "#FFFFFF", "line": line(c["chart_area"]["line"])},
            "plot_area": {
                "inside": c["plot_area"]["inside"],
                "fill": fill(c["plot_area"]["fill"]),
                "line": line(c["plot_area"]["line"]),
            },
            "title": {"text": c["title"]["text"], "font": font(c["title"]["font"]), "box": c["title"].get("box")}
            if c.get("title")
            else None,
            "legend": {
                "font": font(c["legend"]["font"]),
                "box": c["legend"]["box"],
                "entries": len(c["legend"]["entries"]),
            }
            if c.get("legend")
            else None,
            "x_axis": axis(c["x_axis"]),
            "y_axis": axis(c["y_axis"]),
            "decorations": decorations(c["series"]),
            "gap_width": (c.get("gap_width") or [None])[0],
        }
        if c["chart_type"] in (51, 57, 58, 59):  # bar charts: colour per series
            entry["bars"] = [{"name": s["name"], "colour": s["area"]["colour"]} for s in c["series"]]
        out["charts"][name] = entry
    # Chart 17 (incl. core loss) is empty in the legacy tool (its WETH_CL import fails), so it has
    # no series: give it the colours Excel gives the legacy pivot's series in order (Core Loss
    # first, then H1..H5), the Office palette.
    c17 = out["charts"].get("Chart 17")
    if c17 and not c17.get("bars"):
        c17["bars"] = [{"name": n, "colour": c} for n, c in zip(["H0", "H1", "H2", "H3", "H4", "H5"], OFFICE_PALETTE)]
    for name, (base, title, x_title) in DERIVED.items():
        chart = copy.deepcopy(out["charts"][base])
        chart["title"]["text"] = title
        chart["x_axis"]["title"]["text"] = x_title
        out["charts"][name] = chart
    for (name, key), text in AXIS_TITLE_FIXES.items():
        out["charts"][name][key]["title"]["text"] = text
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{len(out['charts'])} charts -> {OUT}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
