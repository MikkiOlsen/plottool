"""Why do rows get geology "NA" in the new tool, and would the legacy tool give them one?

    uv run python tools/na_diagnose.py path\\to\\export.xlsx

Prints counts and column headers only, never values from the file, so the output can be shared.
Per test group: rows, NA in the new tool, NA in the legacy import (modImportData.fncGetData, copied
literally: GEOL read by column position, top = column 2, base = column 3, code = column 5, and an
empty depth taken as 0), and the reasons.
"""

import sys
from collections import Counter
from pathlib import Path

import polars as pl

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from plottool.calc.datasets import DATASETS  # noqa: E402
from plottool.data.xlsx import AgsWorkbook, _number  # noqa: E402


def blank(v) -> bool:
    return v is None or str(v).strip() == ""


def layers_by_point(geol: pl.DataFrame, point: str, top: str, base: str, code: str) -> dict:
    tops, bases = _number(geol[top]).to_list(), _number(geol[base]).to_list()
    out: dict[str, list] = {}
    for p, t, b, c in zip(geol[point].to_list(), tops, bases, geol[code].to_list()):
        out.setdefault(p, []).append((t, b, c))
    return out


def lookup(layers: list, d: float):
    """The VBA loop: top <= d < base wins; d = base also matches, but a later layer can override it."""
    found = None
    for t, b, c in layers:
        if t is None or b is None:
            continue
        if t <= d < b:
            return c
        if d == b:
            found = c
    return found


def main(path: Path) -> None:
    wb = AgsWorkbook(path)
    geol = wb._sheet("GEOL")
    cols = geol.columns
    print("GEOL columns:", ", ".join(cols[:8]), "..." if len(cols) > 8 else "")
    print("LOCA columns:", ", ".join(wb._sheet("LOCA").columns[:8]))
    if len(cols) < 5:
        print("GEOL has fewer than 5 columns: the legacy tool can't read it")
        return
    # legacy: by position; new tool: by name
    legacy = layers_by_point(geol, cols[0], cols[1], cols[2], cols[4])
    new = layers_by_point(geol, "LOCA_ID", "GEOL_TOP", "GEOL_BASE", "GEOL_LEG") if {
        "LOCA_ID", "GEOL_TOP", "GEOL_BASE", "GEOL_LEG"} <= set(cols) else {}
    if (cols[1], cols[2], cols[4]) != ("GEOL_TOP", "GEOL_BASE", "GEOL_LEG"):
        print(f"! the legacy tool reads top/base/code from columns {cols[1]} / {cols[2]} / {cols[4]}; "
              "the new tool from GEOL_TOP / GEOL_BASE / GEOL_LEG")
    norm = {str(p).strip().upper(): p for p in new}

    groups = {}
    for group, depth_col, _ in DATASETS.values():
        groups.setdefault(group, depth_col)
    print()
    print(f"{'group':6} {'rows':>6} {'NA new':>7} {'NA legacy':>9}  reasons for NA in the new tool only")
    for group, depth_col in groups.items():
        if group in ("GEOL",) or group not in wb.sheets:
            continue
        df = wb._sheet(group)
        if "LOCA_ID" not in df.columns or not df.height:
            continue
        depths = _number(df[depth_col]).to_list() if depth_col in df.columns else [None] * df.height
        rows = na_new = na_legacy = 0
        why = Counter()
        for p, d in zip(df["LOCA_ID"].to_list(), depths):
            if blank(p):
                continue  # the new tool skips rows without LOCA_ID
            rows += 1
            got_new = None if d is None else lookup(new.get(p, []), d)
            got_legacy = lookup(legacy.get(p, []), 0.0 if d is None else d)  # VBA: Dim tblDepth As Double
            n, lg = blank(got_new), blank(got_legacy)
            na_new += n
            na_legacy += lg
            if not n or lg:
                continue
            if d is None:
                why["depth empty (legacy: depth 0, top layer)"] += 1
            elif p not in new:
                why["borehole not in GEOL" + (" (differs in spaces/case)" if str(p).strip().upper() in norm else "")] += 1
            elif lookup(new[p], d) is not None or any(t is not None and b is not None and t <= d <= b
                                                      for t, b, _ in new[p]):
                why["layer found, GEOL_LEG empty (legacy column 5 has a value)"] += 1
            else:
                why["depth outside the layers by name, inside by position"] += 1
        reasons = "; ".join(f"{k}: {v}" for k, v in why.most_common()) or "-"
        print(f"{group:6} {rows:6} {na_new:7} {na_legacy:9}  {reasons}")

    print("\nNA in both tools usually means a depth below the logged geology or a borehole without GEOL;")
    print("the legacy charts may hide those points outside their fixed axis limits.")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
