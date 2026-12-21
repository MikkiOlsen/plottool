import sqlite3
from pathlib import Path

import polars as pl
import pytest

from plottool.data import queries
from plottool.data.db import check_read_only, query


@pytest.mark.parametrize("sql", [
    "SELECT * FROM LOCA",
    "  select LOCA_ID from LOCA;",
    "WITH x AS (SELECT 1 AS a) SELECT a FROM x",
])
def test_select_allowed(sql):
    check_read_only(sql)


@pytest.mark.parametrize("sql", [
    "DELETE FROM LOCA",
    "UPDATE LOCA SET LOCA_GL = 0",
    "SELECT 1; DROP TABLE LOCA",
    "INSERT INTO LOCA VALUES (1)",
    "",
])
def test_writes_refused(sql):
    with pytest.raises(PermissionError):
        check_read_only(sql)


def test_connection_is_read_only(conn):
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("DELETE FROM LOCA")


def test_every_group_can_be_read(conn):
    for name, columns in queries.GROUPS.items():
        df = queries.group(conn, name, "DEMO-001")
        assert df.columns == columns, name


def test_location_filter(conn):
    df = queries.group(conn, "LNMC", "DEMO-001", ["B001", "B002"])
    assert set(df["LOCA_ID"].unique()) <= {"B001", "B002"} and df.height > 0


def test_only_known_tables_can_be_queried(conn):
    with pytest.raises(KeyError):
        queries.group(conn, "LOCA; DROP TABLE LOCA", "DEMO-001")


def test_empty_result_keeps_columns(conn):
    df = query(conn, "SELECT LOCA_ID FROM LOCA WHERE LOCA_ID = ?", ["does-not-exist"])
    assert df.columns == ["LOCA_ID"] and df.height == 0


def test_demo_export_reads(tmp_path):
    from plottool import report
    from plottool.data.db import connection
    from plottool.demo_data import make_demo_export

    path = make_demo_export(tmp_path / "export.xlsx", boreholes=2)
    with connection(f"xlsx:///{path}") as conn:
        raw = report.load(conn, "")
    assert all(df.height for df in raw.values())
    data = report.calculate(raw)
    edge = data["RUCS_WETH"].filter(pl.col("LOCA_ID") == "E001").sort("Depth")
    assert edge["GEOL_LEG_C"].to_list() == ["BZ", "BZ", "BZ", "KSK1", "KSK1", "ZZ", "NA"]
    assert edge["WETH_WETH_C"].to_list() == ["H2", "H2", "NA", "H4", "H4", "NA", "NA"]


def test_legacy_export_has_what_the_legacy_import_needs(tmp_path, monkeypatch):
    import fastexcel

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "tools" / "legacy"))
    from legacy_export import EXPORT_EXTRA_COLUMNS, LEGACY_SHEET_COPIES, write_legacy_export

    from plottool.demo_data import demo_tables

    tables = demo_tables(boreholes=2)
    path = write_legacy_export(tmp_path / "legacy.xlsx", tables)
    book = fastexcel.read_excel(path)
    assert set(LEGACY_SHEET_COPIES) <= set(book.sheet_names)
    for sheet, group in LEGACY_SHEET_COPIES.items():  # a copy has the group's rows
        assert book.load_sheet(sheet).height == len(tables[group]), sheet
    for sheet, extra in EXPORT_EXTRA_COLUMNS.items():
        assert set(extra) <= {c.name for c in book.load_sheet(sheet).available_columns()}, sheet


def test_export_check_reports_what_did_not_read(tmp_path):
    import xlsxwriter

    from plottool.data.xlsx import AgsWorkbook

    path = tmp_path / "export.xlsx"
    with xlsxwriter.Workbook(path) as wb:
        loca = wb.add_worksheet("LOCA")
        rows = [["LOCA_ID", "LOCA_FDEP", "LOCA_LOCZ"], ["B1", 10, 5.5], ["", 12, 4], ["B2", "deep", 3]]
        for r, row in enumerate(rows):
            loca.write_row(r, 0, row)
        geol = wb.add_worksheet("GEOL")  # no GEOL_DESC column
        rows = [["LOCA_ID", "GEOL_TOP", "GEOL_BASE", "GEOL_LEG", "GEOL_GEOL", "GEOL_GEO2", "LOCA_STAR"],
                ["B1", 0, "1,5", "ML", "", "", ""]]
        for r, row in enumerate(rows):
            geol.write_row(r, 0, row)
        wb.add_worksheet("LNMC").write_row(0, 0, queries.GROUPS["LNMC"])  # header only
    check = AgsWorkbook(path).check(queries.GROUPS)

    assert check["LOCA"]["rows"] == 2 and check["LOCA"]["no_loca_id"] == 1
    assert check["LOCA"]["not_numbers"] == {"LOCA_FDEP": 1}  # "deep"; empty cells are not counted
    assert check["LOCA"]["missing_columns"] == ["LOCA_STAR", "LOCA_LOCX", "LOCA_LOCY"]
    assert check["GEOL"]["missing_columns"] == ["GEOL_DESC"] and check["GEOL"]["not_numbers"] == {}  # "1,5" reads
    assert check["WETH"]["missing_sheet"] and check["WETH"]["missing_columns"] == []
    assert check["LNMC"] == {"missing_sheet": False, "missing_columns": [], "not_numbers": {},
                             "no_loca_id": 0, "rows": 0}
    remarks = dict(AgsWorkbook.remarks(check))
    assert remarks["WETH"] == ["no sheet"] and remarks["LNMC"] == ["no rows"]
    assert "1 rows without LOCA_ID (skipped)" in remarks["LOCA"]


def test_render_from_export_file(tmp_path, capsys):
    from plottool.cli import main
    from plottool.demo_data import make_demo_export

    path = make_demo_export(tmp_path / "export.xlsx", boreholes=2)
    main(["render", "--file", str(path), "--out", str(tmp_path / "out"), "--formats", "svg", "--workers", "1"])
    out = tmp_path / "out" / "DEMO-CMP"
    assert (out / "tables.xlsx").read_bytes().startswith(b"PK") and len(list(out.glob("*.svg"))) > 40
    assert "Read" in capsys.readouterr().out
