"""Read an AGS export workbook (.xlsx, one sheet per AGS group), read-only.

This is the file format the legacy Excel tool imported (made by the conversion tool from gINT).
Until the tool runs on the server against the gINT database, it is the main input: users upload
it in the web app or pass it to `plottool render --file`. It is also used to run the new tool on
exactly the same input as the legacy tool, so the two can be compared.
Open it with connection("xlsx:///path/to/export.xlsx").
"""

from pathlib import Path

import fastexcel
import polars as pl

TEXT_COLUMNS = {"LOCA_ID", "LOCA_STAR", "SAMP_REF", "SAMP_TYPE", "SAMP_ID", "SPEC_REF", "GEOL_DESC",
                "GEOL_LEG", "GEOL_GEOL", "GEOL_GEO2", "IVAN_TYPE", "PROJ_ID", "PROJ_NAME"}
INTEGER_COLUMNS = {"WETH_WETH", "FRAC_FI"}


def parse_numbers(col: pl.Series) -> pl.Series:
    """A column of cells as numbers: text cells may have a decimal comma; anything else -> null."""
    if col.dtype == pl.String:
        col = col.str.strip_chars().str.replace(",", ".", literal=True)
    return col.cast(pl.Float64, strict=False)


class AgsWorkbook:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.reader = fastexcel.read_excel(self.path)
        self.sheets = set(self.reader.sheet_names)
        self._cache: dict[str, pl.DataFrame] = {}
        # group -> what didn't read cleanly: missing sheet, missing columns (filled empty),
        # cells that aren't numbers, rows without LOCA_ID (dropped). Filled in by read_group.
        self.issues: dict[str, dict] = {}

    def sheet(self, name: str) -> pl.DataFrame:
        """A whole sheet, every cell as text (empty if the sheet is missing)."""
        if name not in self.sheets:
            return pl.DataFrame()
        if name not in self._cache:  # parse types ourselves, consistently
            self._cache[name] = self.reader.load_sheet(name, dtypes="string").to_polars()
        return self._cache[name]

    def projects(self) -> pl.DataFrame:
        proj = self.sheet("PROJ")
        if not proj.height:
            return pl.DataFrame({"PROJ_ID": [self.path.stem], "PROJ_NAME": [self.path.name]})
        name = proj["PROJ_NAME"] if "PROJ_NAME" in proj.columns else proj["PROJ_ID"]
        return pl.DataFrame({"PROJ_ID": proj["PROJ_ID"], "PROJ_NAME": name})

    def read_group(self, name: str, columns: list[str], locations=None) -> pl.DataFrame:
        """The export holds one project, so the project argument isn't needed."""
        df = self.sheet(name)
        issues = {"missing_sheet": name not in self.sheets,
                  "missing_columns": [c for c in columns if c not in df.columns] if name in self.sheets else [],
                  "not_numbers": {}}
        out = {}
        for c in columns:
            col = df[c] if c in df.columns else pl.Series(c, [None] * df.height, dtype=pl.String)
            if c in TEXT_COLUMNS:
                out[c] = col.cast(pl.String)
                continue
            out[c] = parse_numbers(col)
            if c in INTEGER_COLUMNS:
                out[c] = out[c].cast(pl.Int64, strict=False)
            filled = col.cast(pl.String).str.strip_chars().fill_null("") != ""
            bad = int((filled & out[c].is_null()).sum())
            if bad:
                issues["not_numbers"][c] = bad
        result = pl.DataFrame(out, schema={c: out[c].dtype for c in columns}) if columns else pl.DataFrame()
        issues["no_loca_id"] = int(result["LOCA_ID"].is_null().sum())
        issues["rows"] = result.height - issues["no_loca_id"]
        self.issues[name] = issues
        result = result.filter(pl.col("LOCA_ID").is_not_null())
        if locations:
            result = result.filter(pl.col("LOCA_ID").is_in(list(locations)))
        return result.sort("LOCA_ID", maintain_order=True)

    def check(self, groups: dict[str, list[str]]) -> dict[str, dict]:
        """Read every group (group -> columns, e.g. queries.GROUPS) and say what didn't read cleanly,
        per group: rows, missing_sheet, missing_columns, not_numbers {column: cells}, no_loca_id."""
        for name, columns in groups.items():
            self.read_group(name, columns)
        return {name: self.issues[name] for name in groups}

    @staticmethod
    def remarks(check: dict[str, dict]) -> list[tuple[str, list[str]]]:
        """The groups worth mentioning from check() (missing, empty, or with cells that didn't read),
        each with its remarks in words."""
        out = []
        for group, c in check.items():
            notes = ["no sheet"] if c["missing_sheet"] else [] if c["rows"] else ["no rows"]
            if c["missing_columns"]:
                notes.append("missing columns: " + ", ".join(c["missing_columns"]))
            notes += [f"{n} cells in {col} are not numbers (left empty)" for col, n in c["not_numbers"].items()]
            if c["no_loca_id"]:
                notes.append(f"{c['no_loca_id']} rows without LOCA_ID (skipped)")
            if notes:
                out.append((group, notes))
        return out

    def close(self) -> None:
        pass
