"""All data access for the AGS groups lives in this file.

Column names follow the AGS 4.1 export from gINT/GeoGIS that the legacy tool imported. When
the real gINT SQL schema is mapped, change the SQL here and keep the returned column names
the same, so the calculations and figures don't need to change.

`conn` is either a DB-API connection (SQL) or an AGS export workbook (data/xlsx.py), which
reads the same groups from the export file; that is used to compare with the legacy tool.
"""

import polars as pl

from .db import query

SAMPLE = ["LOCA_ID", "SAMP_TOP", "SAMP_REF", "SAMP_TYPE", "SAMP_ID", "SPEC_REF", "SPEC_DPTH"]

# group -> columns to read. Only these tables can be queried (table names can't be parameters).
# Columns missing in a source are added empty, as the legacy macro did (proCheckHeader).
GROUPS = {
    "LOCA": ["LOCA_ID", "LOCA_FDEP", "LOCA_STAR", "LOCA_LOCX", "LOCA_LOCY", "LOCA_LOCZ"],
    "GEOL": ["LOCA_ID", "GEOL_TOP", "GEOL_BASE", "GEOL_DESC", "GEOL_LEG", "GEOL_GEOL", "GEOL_GEO2"],
    "WETH": ["LOCA_ID", "WETH_TOP", "WETH_BASE", "WETH_WETH"],
    "CORE": ["LOCA_ID", "CORE_TOP", "CORE_BASE", "CORE_PREC", "CORE_SREC", "CORE_RQD"],
    "FRAC": ["LOCA_ID", "FRAC_FROM", "FRAC_TO", "FRAC_FI"],
    "ISPT": ["LOCA_ID", "ISPT_TOP", "ISPT_NVAL"],
    "IVAN": ["LOCA_ID", "IVAN_DPTH", "IVAN_TYPE", "IVAN_IVAN", "IVAN_IVAR"],
    "IDEN": ["LOCA_ID", "IDEN_DPTH", "IDEN_BUW"],
    "LNMC": SAMPLE + ["LNMC_MC"],
    "LLPL": SAMPLE + ["LLPL_LL", "LLPL_PL", "LLPL_PI"],
    "GRAG": SAMPLE + ["GRAG_GRAV", "GRAG_SAND", "GRAG_SILT", "GRAG_CLAY", "GRAG_FINE"],
    "GRAT": SAMPLE + ["GRAT_SIZE", "GRAT_PERP"],
    "RUCS": SAMPLE + ["RUCS_MC", "RUCS_UCS", "RUCS_BDEN", "RUCS_BUW", "RUCS_DUW",
                      "RUCS_LRE50", "RUCS_LSTR", "RUCS_SRE50", "RUCS_SSTR"],
    "RDEN": SAMPLE + ["RDEN_MC", "RDEN_BDEN", "RDEN_DDEN", "RDEN_BUW", "RDEN_DUW"],
    "RTEN": SAMPLE + ["RTEN_MC", "RTEN_TENS", "RTEN_BDEN"],
    "RWCO": SAMPLE + ["RWCO_MC"],
}


def _placeholders(values) -> str:
    return ",".join("?" * len(values))


def projects(conn) -> pl.DataFrame:
    if hasattr(conn, "projects"):
        return conn.projects()
    return query(conn, "SELECT PROJ_ID, PROJ_NAME FROM PROJ ORDER BY PROJ_ID")


def group(conn, name: str, project: str, locations=None) -> pl.DataFrame:
    """All rows of one AGS group for a project (optionally only some locations)."""
    columns = GROUPS[name]  # KeyError for anything not in the list
    if hasattr(conn, "read_group"):
        return conn.read_group(name, columns, locations)
    sql = f"SELECT {', '.join(columns)} FROM {name} WHERE PROJ_ID = ?"
    params = [project]
    if locations:
        sql += f" AND LOCA_ID IN ({_placeholders(locations)})"
        params += list(locations)
    return query(conn, sql + " ORDER BY LOCA_ID", params)


def all_groups(conn, project: str) -> dict[str, pl.DataFrame]:
    return {name: group(conn, name, project) for name in GROUPS}


def locations(conn, project: str) -> pl.DataFrame:
    return group(conn, "LOCA", project)


def geology_codes(conn, project: str) -> list[str]:
    codes = group(conn, "GEOL", project)["GEOL_LEG"].drop_nulls().unique().sort()
    return [c for c in codes.to_list() if c]


def weathering_classes(conn, project: str) -> list[str]:
    classes = group(conn, "WETH", project)["WETH_WETH"].drop_nulls().unique().sort()
    return [f"H{v}" for v in classes.to_list()]
