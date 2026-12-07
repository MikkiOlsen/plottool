import sqlite3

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


def test_demo_export_reads_like_the_legacy_input(tmp_path):
    import fastexcel

    from plottool import report
    from plottool.data.db import connection
    from plottool.demo_data import LEGACY_SHEET_COPIES, make_demo_export

    path = make_demo_export(tmp_path / "export.xlsx", boreholes=2)
    assert set(LEGACY_SHEET_COPIES) <= set(fastexcel.read_excel(path).sheet_names)
    with connection(f"xlsx:///{path}") as conn:
        raw = report.load(conn, "")
    assert all(df.height for df in raw.values())
    data = report.calculate(raw)
    edge = data["RUCS_WETH"].filter(pl.col("LOCA_ID") == "E001").sort("Depth")
    assert edge["GEOL_LEG_C"].to_list() == ["BZ", "BZ", "BZ", "KSK1", "KSK1", "ZZ", "NA"]
    assert edge["WETH_WETH_C"].to_list() == ["H2", "H2", "NA", "H4", "H4", "NA", "NA"]
