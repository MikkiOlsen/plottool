"""Export every legacy chart as a PNG and dump its formatting (fonts, axes, gridlines, legend,
plot area, number formats) to JSON, so the new figures can be made to look the same.

    uv run --with pywin32 python tools/legacy/legacy_chart_format.py out/legacy-single/legacy_run.xlsm out/legacy-format

Opens the workbook read-only in its own Excel instance (use a workbook from tools/legacy/legacy_run.py,
which has the charts filled in). Writes <chart name>.png and format.json to the output folder.
"""

import json
import sys
from pathlib import Path

import win32com.client

SHEETS = ["Dashboard_Soil", "Dashboard_Rock", "Tables_Rock"]


def get(obj, *path):
    """obj.a.b.c, or None if any step fails (many properties don't exist for every chart)."""
    try:
        for p in path:
            obj = getattr(obj, p)
        if isinstance(obj, (str, int, float, bool)) or obj is None:
            return obj
        return str(obj)
    except Exception:
        return None


def colour(c):
    if not isinstance(c, int) or c < 0:
        return c
    return f"#{c & 0xFF:02X}{(c >> 8) & 0xFF:02X}{(c >> 16) & 0xFF:02X}"


def font(f) -> dict:
    return {
        "name": get(f, "Name"),
        "size": get(f, "Size"),
        "bold": get(f, "Bold"),
        "italic": get(f, "Italic"),
        "colour": colour(get(f, "Color")),
    }


def line(fmt) -> dict:
    return {
        "visible": get(fmt, "Line", "Visible"),
        "colour": colour(get(fmt, "Line", "ForeColor", "RGB")),
        "weight": get(fmt, "Line", "Weight"),
        "dash": get(fmt, "Line", "DashStyle"),
        "transparency": get(fmt, "Line", "Transparency"),
    }


def fill(fmt) -> dict:
    return {
        "visible": get(fmt, "Fill", "Visible"),
        "colour": colour(get(fmt, "Fill", "ForeColor", "RGB")),
        "transparency": get(fmt, "Fill", "Transparency"),
    }


def axis(ch, kind) -> dict:
    try:
        ax = ch.Axes(kind)
    except Exception:
        return {}
    out = {
        k: get(ax, p)
        for k, p in [
            ("min", "MinimumScale"),
            ("max", "MaximumScale"),
            ("min_auto", "MinimumScaleIsAuto"),
            ("max_auto", "MaximumScaleIsAuto"),
            ("major_unit", "MajorUnit"),
            ("major_unit_auto", "MajorUnitIsAuto"),
            ("minor_unit", "MinorUnit"),
            ("scale_type", "ScaleType"),
            ("log_base", "LogBase"),
            ("reversed", "ReversePlotOrder"),
            ("crosses", "Crosses"),
            ("crosses_at", "CrossesAt"),
            ("tick_label_position", "TickLabelPosition"),
            ("major_tick", "MajorTickMark"),
            ("minor_tick", "MinorTickMark"),
            ("number_format", "TickLabels.NumberFormat"),
            ("has_major_grid", "HasMajorGridlines"),
            ("has_minor_grid", "HasMinorGridlines"),
            ("has_title", "HasTitle"),
        ]
    }
    out["number_format"] = get(ax, "TickLabels", "NumberFormat")
    out["tick_font"] = font(ax.TickLabels.Font) if get(ax, "TickLabels") else None
    out["line"] = line(ax.Format)
    if ax.HasTitle:
        out["title"] = {
            "text": get(ax, "AxisTitle", "Text"),
            "font": font(ax.AxisTitle.Font),
            "orientation": get(ax, "AxisTitle", "Orientation"),
            "box": [
                get(ax, "AxisTitle", "Left"),
                get(ax, "AxisTitle", "Top"),
                get(ax, "AxisTitle", "Width"),
                get(ax, "AxisTitle", "Height"),
            ],
        }
    if ax.HasMajorGridlines:
        out["major_grid"] = line(ax.MajorGridlines.Format)
    if ax.HasMinorGridlines:
        out["minor_grid"] = line(ax.MinorGridlines.Format)
    return out


def chart_format(co) -> dict:
    ch = co.Chart
    out = {
        "sheet": co.Parent.Name,
        "size_pt": [co.Width, co.Height],
        "chart_type": get(ch, "ChartType"),
        "chart_area": {
            "fill": fill(ch.ChartArea.Format),
            "line": line(ch.ChartArea.Format),
            "font": font(ch.ChartArea.Font),
        },
        "plot_area": {
            "inside": [
                get(ch.PlotArea, "InsideLeft"),
                get(ch.PlotArea, "InsideTop"),
                get(ch.PlotArea, "InsideWidth"),
                get(ch.PlotArea, "InsideHeight"),
            ],
            "fill": fill(ch.PlotArea.Format),
            "line": line(ch.PlotArea.Format),
        },
        "has_title": ch.HasTitle,
        "has_legend": ch.HasLegend,
        "x_axis": axis(ch, 1),
        "y_axis": axis(ch, 2),
    }
    if ch.HasTitle:
        out["title"] = {
            "text": get(ch, "ChartTitle", "Text"),
            "font": font(ch.ChartTitle.Font),
            "box": [
                get(ch, "ChartTitle", "Left"),
                get(ch, "ChartTitle", "Top"),
                get(ch, "ChartTitle", "Width"),
                get(ch, "ChartTitle", "Height"),
            ],
        }
    if ch.HasLegend:
        lg = ch.Legend
        out["legend"] = {
            "position": get(lg, "Position"),
            "font": font(lg.Font),
            "box": [get(lg, "Left"), get(lg, "Top"), get(lg, "Width"), get(lg, "Height")],
            "fill": fill(lg.Format),
            "line": line(lg.Format),
            "entries": [get(e, "LegendKey", "MarkerStyle") for e in lg.LegendEntries()],
        }
    out["series"] = [series(s) for s in ch.FullSeriesCollection()]
    out["gap_width"] = get_gap(ch)
    out["shapes"] = [
        {
            "type": get(sh, "Type"),
            "text": get(sh, "TextFrame2", "TextRange", "Text"),
            "box": [get(sh, "Left"), get(sh, "Top"), get(sh, "Width"), get(sh, "Height")],
            "font": {
                "name": get(sh, "TextFrame2", "TextRange", "Font", "Name"),
                "size": get(sh, "TextFrame2", "TextRange", "Font", "Size"),
                "bold": get(sh, "TextFrame2", "TextRange", "Font", "Bold"),
                "colour": colour(get(sh, "TextFrame2", "TextRange", "Font", "Fill", "ForeColor", "RGB")),
            },
            "line": line(sh),
            "fill": fill(sh),
        }
        for sh in ch.Shapes
    ]
    return out


def get_gap(ch):
    try:
        return [get(g, "GapWidth") for g in ch.ChartGroups()]
    except Exception:
        return None


def series(s) -> dict:
    out = {
        "name": get(s, "Name"),
        "formula": get(s, "Formula"),
        "chart_type": get(s, "ChartType"),
        "plot_order": get(s, "PlotOrder"),
        "marker": get(s, "MarkerStyle"),
        "size": get(s, "MarkerSize"),
        "fill": colour(get(s, "MarkerBackgroundColor")),
        "edge": colour(get(s, "MarkerForegroundColor")),
        "line": line(s.Format),
        "area": fill(s.Format),
        "axis_group": get(s, "AxisGroup"),
        "has_labels": get(s, "HasDataLabels"),
    }
    name = out["name"] or ""
    if name.startswith("Keep_") or out["chart_type"] in (51, 52, 57, 58, 59):  # decorations and bar charts
        try:
            out["x"] = list(s.XValues)
            out["y"] = list(s.Values)
        except Exception:
            pass
        try:
            out["points"] = [{"fill": colour(get(p, "Format", "Fill", "ForeColor", "RGB"))} for p in s.Points()]
        except Exception:
            pass
    if out["has_labels"]:
        labels = []
        for i in range(1, s.Points().Count + 1):
            p = s.Points(i)
            if get(p, "HasDataLabel"):
                labels.append(
                    {
                        "point": i,
                        "text": get(p, "DataLabel", "Text"),
                        "position": get(p, "DataLabel", "Position"),
                        "font": font(p.DataLabel.Font),
                        "left": get(p, "DataLabel", "Left"),
                        "top": get(p, "DataLabel", "Top"),
                    }
                )
        out["labels"] = labels
    return out


def main(workbook: Path, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    xl = win32com.client.DispatchEx("Excel.Application")
    xl.Visible = False
    xl.DisplayAlerts = False
    wb = xl.Workbooks.Open(str(workbook.resolve()), ReadOnly=True)
    formats = {}
    try:
        for sheet in SHEETS:
            wb.Sheets(sheet).Activate()
            for co in wb.Sheets(sheet).ChartObjects():
                co.Activate()  # Export writes an empty file for a chart that isn't active
                png = out / f"{co.Name}.png"
                for _ in range(3):
                    co.Chart.Export(str(png.resolve()))
                    if png.stat().st_size:
                        break
                formats[co.Name] = chart_format(co)
        (out / "format.json").write_text(json.dumps(formats, indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"{len(formats)} charts -> {out}")
    finally:
        wb.Close(False)
        xl.Quit()


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
