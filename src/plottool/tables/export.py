"""Tables -> Excel workbook (numbers stay numbers, so Danish Excel shows decimal commas itself)."""

import io
import re

import polars as pl
import xlsxwriter


def _sheet_name(title: str, used: set[str]) -> str:
    base = re.sub(r"[\[\]:*?/\\]", "", title)[:28]
    name, n = base, 2
    while name.lower() in used:
        name, n = f"{base[:25]} ({n})", n + 1
    used.add(name.lower())
    return name


def _runs(flags: list[bool]) -> list[tuple[int, int]]:
    """The stretches of True as (first, end) row indices, end exclusive."""
    runs, start = [], None
    for i, flag in enumerate([*flags, False]):
        if flag and start is None:
            start = i
        elif not flag and start is not None:
            runs.append((start, i))
            start = None
    return runs


def to_xlsx(
    tables: list[tuple[str, pl.DataFrame]], note: str = "", highlight: dict[str, list[bool]] | None = None
) -> bytes:
    """highlight: table title -> one flag per row; flagged rows get a yellow fill."""
    buf = io.BytesIO()
    book = xlsxwriter.Workbook(buf, {"in_memory": True, "nan_inf_to_errors": True})
    bold = book.add_format({"bold": True})
    header = book.add_format({"bold": True, "bottom": 1, "text_wrap": True, "valign": "bottom"})
    number = book.add_format({"num_format": "0.00"})
    integer = book.add_format({"num_format": "0"})
    lines = book.add_format({"text_wrap": True, "valign": "top"})  # cells with a line break
    fill = book.add_format({"bg_color": "#FFE699"})
    used: set[str] = set()
    for title, df in tables:
        sheet = book.add_worksheet(_sheet_name(title, used))
        sheet.write(0, 0, title, bold)
        if note:
            sheet.write(1, 0, note)
        top = 3
        for c, name in enumerate(df.columns):
            sheet.write(top, c, name, header)
            dtype = df.schema[name]
            fmt = integer if dtype.is_integer() else number if dtype.is_float() else None
            for r, value in enumerate(df[name].to_list(), start=top + 1):
                if value is None or (isinstance(value, float) and value != value):
                    continue
                sheet.write(r, c, value, lines if isinstance(value, str) and "\n" in value else fmt)
            sheet.set_column(c, c, max(10, min(28, len(name) + 2)))
        flags = (highlight or {}).get(title, [])
        for start, end in _runs(flags):  # a conditional format keeps each cell's number format
            sheet.conditional_format(
                top + 1 + start,
                0,
                top + end,
                max(df.width - 1, 0),
                {"type": "formula", "criteria": "TRUE", "format": fill},
            )
        sheet.freeze_panes(top + 1, 0)
    book.close()
    return buf.getvalue()
