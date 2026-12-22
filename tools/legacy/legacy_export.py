"""Write an AGS export workbook the legacy Excel tool can import: the plain export
(plottool.demo_data.write_export) plus the sheets and columns the legacy import needs.

    uv run python tools/legacy/legacy_export.py [data/legacy-export.xlsx] [--boreholes 4] [--seed 7]

writes the synthetic demo export (plottool.demo_data.demo_tables). tools/legacy/hypothesis_exports.py
writes its random exports with write_legacy_export too.
"""

import argparse
from pathlib import Path

from plottool.demo_data import demo_tables, write_export

# The legacy import reads a sheet named after each of its datasets, not after the AGS group
# (modImportData.fncGetgINTData; legacy bug 5), so these copies must be in the export for those
# charts to work.
LEGACY_SHEET_COPIES = {
    "RUCS_WETH": "RUCS",
    "RUCS_GEO": "RUCS",
    "RUCS_YNG": "RUCS",
    "RUCS_DEN": "RUCS",
    "RDEN_DEN": "RDEN",
    "WETH_CL": "WETH",
}

# Columns the export has besides those this tool reads (sheet -> column -> value(row, row number)).
# The legacy Power Queries fail, leaving their pivot tables empty, if a column they type is
# missing (legacy bug 6): the standard AGS ones below, and on the RUCS copies two columns from the
# old gINT database (a real AGS export never has those, so the legacy RUCS tables are always empty).
_OLD_GINT = {"GintRecID": lambda row, n: n, "SAMP_Depth": lambda row, n: row.get("SAMP_TOP")}
EXPORT_EXTRA_COLUMNS = {
    "GRAG": {"GRAG_VCRE": lambda row, n: None},
    "FRAC": {"FRAC_REM": lambda row, n: None},
    "IDEN": {"IDEN_IDEN": lambda row, n: None if row.get("IDEN_BUW") is None else round(row["IDEN_BUW"] / 9.81, 2)},
    "RTEN": {"Bulk Density": lambda row, n: row.get("RTEN_BDEN")},  # the legacy sheet's name for it
    **dict.fromkeys(("RUCS_WETH", "RUCS_GEO", "RUCS_YNG", "RUCS_DEN"), _OLD_GINT),
}


def write_legacy_export(path: Path, tables: dict[str, list[dict]]) -> Path:
    return write_export(path, tables, LEGACY_SHEET_COPIES, EXPORT_EXTRA_COLUMNS)


def main() -> None:
    parser = argparse.ArgumentParser(description="Write the synthetic demo export for the legacy Excel tool.")
    parser.add_argument("path", type=Path, nargs="?", default=Path("data/legacy-export.xlsx"))
    parser.add_argument("--boreholes", type=int, default=4)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    print(f"Created {write_legacy_export(args.path, demo_tables(args.boreholes, args.seed))}")


if __name__ == "__main__":
    main()
