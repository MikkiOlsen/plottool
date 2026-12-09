"""Read-only database access.

The tool must never write to the database. This is enforced in three places:
  1. On the server: a database login that only has SELECT rights (the real protection).
  2. Here: SQLite is opened in read-only mode.
  3. Here: query() refuses anything that is not a single SELECT statement.
"""

import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import polars as pl

_WRITE_WORDS = re.compile(
    r"\b(insert|update|delete|merge|drop|alter|create|truncate|exec|execute|grant|revoke)\b",
    re.IGNORECASE,
)


def connect(url: str):
    """Open a read-only connection.

    sqlite:///path/to/file.sqlite  -> local demo database
    xlsx:///path/to/export.xlsx    -> AGS export workbook, for comparing with the legacy tool
    mssql://...                    -> the real gINT database (added when we move to the server)
    """
    if url.startswith("xlsx:///"):
        from .xlsx import AgsWorkbook

        path = Path(url.removeprefix("xlsx:///")).resolve()
        if not path.exists():
            raise FileNotFoundError(path)
        return AgsWorkbook(path)
    if url.startswith("sqlite:///"):
        path = Path(url.removeprefix("sqlite:///")).resolve()
        if not path.exists():
            raise FileNotFoundError(path)
        return sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    if url.startswith("mssql"):
        raise NotImplementedError("SQL Server support is added on the server (pyodbc)")
    raise ValueError(f"Unknown database url: {url}")


@contextmanager
def connection(url: str):
    """`with connection(url) as conn:` opens a read-only connection and always closes it."""
    conn = connect(url)
    try:
        yield conn
    finally:
        conn.close()


def check_read_only(sql: str) -> None:
    """Raise if the SQL is not a single SELECT (or WITH ... SELECT) statement."""
    statement = sql.strip().rstrip(";")
    first_word = statement.split(None, 1)[0].upper() if statement else ""
    if first_word not in ("SELECT", "WITH") or ";" in statement or _WRITE_WORDS.search(statement):
        raise PermissionError(f"Only single SELECT statements are allowed:\n{sql}")


def query(conn, sql: str, params: tuple | list = ()) -> pl.DataFrame:
    """Run a SELECT and return the result as a Polars DataFrame.

    Works with any DB-API connection (sqlite3 locally, pyodbc on the server).
    Use '?' placeholders for parameters; never paste values into the SQL string.
    """
    check_read_only(sql)
    cursor = conn.cursor()
    try:
        cursor.execute(sql, params)
        columns = [d[0] for d in cursor.description]
        rows = cursor.fetchall()
    finally:
        cursor.close()
    return pl.DataFrame(rows, schema=columns, orient="row", infer_schema_length=None)
