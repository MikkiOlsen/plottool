"""Summary tables: the legacy Data Model pivot tables (Tables_Soil / Tables_Rock).

Verified against the legacy tool's own pivot output on the same input (2026-12-04, and on
synthetic data with every group on 2026-12-07, see docs/legacy/rules.md):
"Range, Min" / "Conservative Mean" / "Range, Max" are the 5th / 40th / 95th percentiles
(Excel PERCENTILE.INC, percentiles from Settings.tblRangeMinMax), St. Dev is the sample
standard deviation, and mean, st. dev and percentiles are rounded per measure (DECIMALS).

Row order, as in the legacy pivots: tables with one row per geology unit (the legacy pivots
with an "Index" column) order the units by their average top depth in GEOL (the legacy
dimGEOL query); all other tables order geology alphabetically, NA last. Level bands go from
high to low.
"""

import math
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

import polars as pl

from ..figures import styles
from ..figures.special import thickness_share

GROUP_LABELS = {
    "GEOL_LEG_C": "Geology",
    "WETH_WETH_C": "Weathering",
    "LVL_CAT": "Level band",
    "TYPE": "Type",
    "LOCA_ID": "Point",
}

# Decimals the legacy measures round to, per unit; a table can override it ("decimals"), as
# the legacy rounding is set per measure (SPT N: 1, RQD %: 0, E50 MPa: 0; the _Decimal
# measures in the legacy Data Model). Verified for %, kPa, MPa
# (RTEN), kN/m3 (RDEN), SPT and RQD.
DECIMALS = {"%": 1, "kPa": 0, "-": 0, "MPa": 1, "kN/m3": 1}


@dataclass(frozen=True)
class TableSpec:
    id: str
    section: str
    title: str
    dataset: str
    kind: str = "stats"  # stats | summary | fractions | fractions_compact | thickness | points | averages
    params: dict = field(default_factory=dict)


def _stats(id_, section, title, dataset, value, unit, by=("GEOL_LEG_C",), **extra):
    if list(by) == ["GEOL_LEG_C"]:
        extra.setdefault("geology_order", "depth")  # the legacy pivots with an Index column
    return TableSpec(id_, section, title, dataset, params=dict(value=value, unit=unit, by=list(by), **extra))


TABLES: list[TableSpec] = [
    _stats("t_lnmc", "Soil", "Moisture content of soil", "LNMC", "LNMC_MC", "%"),
    _stats("t_ivan", "Soil", "Vane shear strength", "IVAN", "IVAN_IVAN", "kPa"),
    _stats(
        "t_ivan_lvl",
        "Soil",
        "Vane shear strength per level band",
        "IVAN",
        "IVAN_IVAN",
        "kPa",
        by=("LVL_CAT", "GEOL_LEG_C"),
    ),
    _stats("t_llpl", "Soil", "Plasticity index", "LLPL", "LLPL_PI", "%"),
    _stats("t_ispt", "Soil", "SPT N", "ISPT", "ISPT_NVAL", "-", decimals=1),
    TableSpec(
        "t_grag",
        "Soil",
        "Grain size fractions",
        "GRAG",
        kind="fractions",
        params=dict(
            columns={
                "GRAG_GRAV": "Gravel",
                "GRAG_SAND": "Sand",
                "GRAG_SILT": "Silt",
                "GRAG_CLAY": "Clay",
                "GRAG_FINE": "Fines",
            }
        ),
    ),
    TableSpec(
        "t_grag_compact",
        "Soil",
        "Grain size fractions, compact: mean (min–max), (st. dev) [%]",
        "GRAG",
        kind="fractions_compact",  # legacy pvtGRAG_Compact, same column order
        params=dict(
            columns={
                "GRAG_FINE": "Fines",
                "GRAG_SAND": "Sand",
                "GRAG_GRAV": "Gravel",
                "GRAG_CLAY": "Clay",
                "GRAG_SILT": "Silt",
            }
        ),
    ),
    TableSpec("t_points", "Soil", "Points", "LOCA", kind="points"),
    _stats("t_rwco", "Rock", "Moisture content of rock (RWCO)", "RWCO", "RWCO_MC", "%"),
    _stats("t_rucs_mc", "Rock", "Moisture content of rock (RUCS)", "RUCS_GEO", "RUCS_MC", "%"),
    _stats("t_iden", "Rock", "Density of rock – geophysical", "IDEN", "IDEN_BUW", "kN/m3"),
    _stats("t_rden", "Rock", "Unit weight of rock (RDEN)", "RDEN_DEN", "DUW_BUW", "kN/m3", by=("GEOL_LEG_C", "TYPE")),
    TableSpec(
        "t_rden_bden",
        "Rock",
        "Bulk density of rock (RDEN)",
        "RDEN",
        kind="summary",
        params=dict(value="RDEN_BDEN", unit="g/cm^3", decimals=2),
    ),
    _stats(
        "t_ucs_weth",
        "Rock",
        "UCS per weathering class",
        "RUCS_WETH",
        "RUCS_UCS",
        "MPa",
        by=("GEOL_LEG_C", "WETH_WETH_C"),
    ),
    _stats("t_ucs_lvl", "Rock", "UCS per level band", "RUCS_WETH", "RUCS_UCS", "MPa", by=("GEOL_LEG_C", "LVL_CAT")),
    TableSpec(
        "t_ucs",
        "Rock",
        "UCS per geology unit",
        "RUCS_WETH",
        kind="summary",
        params=dict(value="RUCS_UCS", unit="MPa", kpa_if_soft=True),
    ),
    _stats(
        "t_rten", "Rock", "Brazilian tensile strength", "RTEN", "RTEN_TENS", "MPa", by=("GEOL_LEG_C", "WETH_WETH_C")
    ),
    _stats(
        "t_e50_ep",
        "Rock",
        "Youngs modulus E50 (end plates)",
        "RUCS_YNG",
        "RUCS_E50",
        "MPa",
        by=("GEOL_LEG_C", "WETH_WETH_C"),
        where=("TYPE", "End plates"),
        decimals=0,
    ),
    _stats(
        "t_e50_sg",
        "Rock",
        "Youngs modulus E50 (strain gauges)",
        "RUCS_YNG",
        "RUCS_E50",
        "MPa",
        by=("GEOL_LEG_C", "WETH_WETH_C"),
        where=("TYPE", "Strain gauges"),
        decimals=0,
    ),
    _stats("t_rqd", "Rock", "RQD", "CORE", "CORE_RQD", "%", decimals=0),
    TableSpec(
        "t_averages",
        "Rock",
        "Average strength and stiffness per geology unit (weighted by weathering class thickness)",
        "",
        kind="averages",
    ),
    TableSpec(
        "t_weth",
        "Weathering",
        "Induration (weathering) distribution",
        "WETH",
        kind="thickness",
        params=dict(cls="WETH_WETH_C", classes=["H1", "H2", "H3", "H4", "H5"]),
    ),
    TableSpec(
        "t_weth_cl",
        "Weathering",
        "Induration distribution incl. core loss",
        "WETH_CL",
        kind="thickness",
        params=dict(cls="WETH_WETH_C", classes=["H0", "H1", "H2", "H3", "H4", "H5"]),
    ),
    TableSpec(
        "t_frac",
        "Weathering",
        "Fracture index distribution",
        "FRAC",
        kind="thickness",
        params=dict(cls="FI_CLASS", classes=["FI1", "FI2", "FI3", "FI4", "FI5"]),
    ),
]

BY_ID = {t.id: t for t in TABLES}
SECTIONS = ["Soil", "Rock", "Weathering"]
NOTE = (
    "P5 / P40 / P95 = 5th / 40th / 95th percentile ('Range, Min' / "
    "'Conservative Mean' / 'Range, Max'); St. Dev = sample standard deviation."
)


def _excel_round_value(v: float | None, step: Decimal) -> float | None:
    if v is None or not math.isfinite(v):
        return v
    shown = Decimal(f"{v:.15g}")
    return float(shown.copy_abs().quantize(step, rounding=ROUND_HALF_UP).copy_sign(shown))


def excel_round(expr: pl.Expr, decimals: int) -> pl.Expr:
    """Round like Excel/DAX ROUND: halves away from zero, on the number as Excel shows it (15
    significant digits). 14.85 is stored as 14.8499999... in binary and Excel still rounds it to
    14.9; 5701.4999999999945 shows as 5701.49999999999 and rounds to 5701. In decimal arithmetic:
    float arithmetic can't get every case right. Element-wise; not for use inside an aggregation."""
    step = Decimal(1).scaleb(-decimals)
    return expr.map_batches(
        lambda s: pl.Series(s.name, [_excel_round_value(v, step) for v in s.to_list()], dtype=pl.Float64),
        return_dtype=pl.Float64,
        is_elementwise=True,
    )


def percentiles() -> list[float]:
    return styles.config()["range_percentiles"]


def geology_by_depth(geol: pl.DataFrame) -> list[str]:
    """Geology codes by average top depth of their GEOL layers (legacy dimGEOL "Index")."""
    g = geol.filter(pl.col("GEOL_LEG").is_not_null() & (pl.col("GEOL_LEG") != "NA"))
    avg = g.group_by("GEOL_LEG", maintain_order=True).agg(pl.col("GEOL_TOP").mean().alias("avg"))
    return avg.sort("avg", maintain_order=True)["GEOL_LEG"].to_list()


def _band_top(label: str | None) -> float:
    """Upper limit of a level band label ('6 to 4' -> 6, '> 6' -> inf, '< −6' -> -inf)."""
    if not label:
        return float("-inf")
    s = label.replace("−", "-")
    if s.startswith(">"):
        return float("inf")
    if s.startswith("<"):
        return float("-inf")
    return float(s.split(" to ")[0])


def _sort_groups(df: pl.DataFrame, by: list[str], depth_order: list[str] | None = None) -> pl.DataFrame:
    keys = []
    for b in by:
        col = pl.col(b)
        if b == "GEOL_LEG_C":
            keys.append((col == "NA").alias(f"_{b}_na"))  # NA (legacy "(blank)") last
            if depth_order is not None:
                keys.append(
                    col.replace_strict(depth_order, list(range(len(depth_order))), default=len(depth_order)).alias(
                        f"_{b}_rank"
                    )
                )
        elif b == "LVL_CAT":
            keys.append((-col.map_elements(_band_top, return_dtype=pl.Float64)).alias(f"_{b}_rank"))
        keys.append(col)
    return df.sort(keys)


def stats_table(
    df: pl.DataFrame,
    value: str,
    by: list[str],
    unit: str = "",
    where=None,
    decimals: int | None = None,
    depth_order: list[str] | None = None,
) -> pl.DataFrame:
    """depth_order: geology codes in legacy Index order (geology_by_depth); else alphabetical."""
    if where:
        df = df.filter(pl.col(where[0]) == where[1])
    v = pl.col(value).drop_nulls()
    p = percentiles()
    u = f" [{unit}]" if unit else ""
    stats_cols = [f"Min{u}", f"Max{u}", f"Mean{u}", f"St. Dev{u}", *[f"P{q:g}{u}" for q in p]]
    out = (
        df.filter(pl.col(value).is_not_null())
        .group_by(by)
        .agg(
            v.count().alias("No. Tests"),
            v.min().alias(stats_cols[0]),
            v.max().alias(stats_cols[1]),
            v.mean().alias(stats_cols[2]),
            v.std().alias(stats_cols[3]),
            *[v.quantile(q / 100, "linear").alias(col) for q, col in zip(p, stats_cols[4:])],
        )
    )
    decimals = DECIMALS.get(unit) if decimals is None else decimals
    if decimals is not None:  # the legacy measures round mean, st. dev and percentiles (not min/max)
        out = out.with_columns(excel_round(pl.col(stats_cols[2:]), decimals))
    out = _sort_groups(out, by, depth_order)
    return out.rename({b: GROUP_LABELS.get(b, b) for b in by})


def in_kpa_if_soft(df: pl.DataFrame, value: str) -> tuple[pl.DataFrame, str]:
    """An MPa column in kPa when the median test is below 1 MPa, so soft material shows whole kPa
    instead of 0.x MPa; one strong outlier doesn't switch the whole table."""
    median = df[value].median()
    if median is not None and median < 1:
        return df.with_columns(pl.col(value) * 1000), "kPa"
    return df, "MPa"


def summary_table(df: pl.DataFrame, value: str, unit: str, decimals: int, depth_order: list[str]) -> pl.DataFrame:
    """Per geology unit: number of tests, min, max, average and st. dev. The tool's own table, not a
    legacy pivot: no percentiles, and its own column names."""
    u = f" [{unit}]"
    out = stats_table(df, value, ["GEOL_LEG_C"], unit, decimals=decimals, depth_order=depth_order)
    return out.select(
        pl.col("Geology").alias("Geo. unit"),
        "No. Tests",
        f"Min{u}",
        f"Max{u}",
        pl.col(f"Mean{u}").alias(f"Average{u}"),
        pl.col(f"St. Dev{u}").alias(f"St. dev{u}"),
    )


def fractions_compact_table(df: pl.DataFrame, columns: dict[str, str], depth_order: list[str]) -> pl.DataFrame:
    """One cell per unit and fraction, "mean\\n (min-max), (st. dev)" in whole %, "-" for the
    st. dev of a single test (the legacy measure measAverage on pvtGRAG_Compact)."""

    def fmt(v):
        return "-" if v is None else str(int(pl.select(excel_round(pl.lit(float(v)), 0)).item()))

    long = df.unpivot(index=["GEOL_LEG_C"], on=list(columns), variable_name="f", value_name="v").drop_nulls("v")
    cells = long.group_by("GEOL_LEG_C", "f").agg(
        pl.col("v").mean().alias("mean"),
        pl.col("v").min().alias("min"),
        pl.col("v").max().alias("max"),
        pl.col("v").std().alias("sd"),
    )
    text = {
        (r["GEOL_LEG_C"], r["f"]): f"{fmt(r['mean'])}\n ({fmt(r['min'])}-{fmt(r['max'])}), ({fmt(r['sd'])})"
        for r in cells.iter_rows(named=True)
    }
    units = _sort_groups(cells.select("GEOL_LEG_C").unique(), ["GEOL_LEG_C"], depth_order)["GEOL_LEG_C"]
    return pl.DataFrame(
        [{"Geology": u, **{name: text.get((u, col)) for col, name in columns.items()}} for u in units],
        schema={"Geology": pl.String, **dict.fromkeys(columns.values(), pl.String)},
    )


def fractions_table(df: pl.DataFrame, columns: dict[str, str]) -> pl.DataFrame:
    long = df.unpivot(index=["GEOL_LEG_C"], on=list(columns), variable_name="Fraction", value_name="v")
    long = long.with_columns(pl.col("Fraction").replace_strict(columns))
    return stats_table(long, "v", ["Fraction", "GEOL_LEG_C"], unit="%")  # legacy: per fraction, then unit


def thickness_table(df: pl.DataFrame, cls: str, classes: list[str]) -> pl.DataFrame:
    """% of logged thickness per class: one row for all, then one row per geology unit."""

    def row(share: pl.DataFrame) -> dict:
        lookup = dict(zip(share[cls].to_list(), share["percent"].to_list()))
        return {c: lookup.get(c, 0.0) for c in classes}

    if not df["Layer_Thickness"].sum():  # nothing logged: an empty table, like the legacy pivot
        return pl.DataFrame(
            schema={"Geology": pl.String, "Thickness (m)": pl.Float64, **{f"{c} (%)": pl.Float64 for c in classes}}
        )
    rows = [{"Geology": "All", "Thickness (m)": df["Layer_Thickness"].sum(), **row(thickness_share(df, cls))}]
    for code in _sort_groups(df.select("GEOL_LEG_C").unique(), ["GEOL_LEG_C"])["GEOL_LEG_C"]:
        part = df.filter(pl.col("GEOL_LEG_C") == code)
        if not part["Layer_Thickness"].sum():
            continue  # nothing logged in this unit
        rows.append(
            {"Geology": code, "Thickness (m)": part["Layer_Thickness"].sum(), **row(thickness_share(part, cls))}
        )
    return pl.DataFrame(rows).rename({c: f"{c} (%)" for c in classes})


def points_table(loca: pl.DataFrame, geol: pl.DataFrame, geology=None) -> pl.DataFrame:
    """Per point: coordinates, ground level, hole depth, and top/base of the selected geology."""
    g = geol if not geology else geol.filter(pl.col("GEOL_LEG").is_in(list(geology)))
    span = g.group_by("LOCA_ID").agg(
        pl.col("GEOL_TOP").min().alias("Top (m)"),
        pl.col("GEOL_BASE").max().alias("Base (m)"),
        (pl.col("GEOL_BASE") - pl.col("GEOL_TOP")).sum().alias("Thickness (m)"),
    )
    # AGS: LOCA_LOCX = easting, LOCA_LOCY = northing (the legacy macro labelled them the other way round)
    out = loca.select(
        pl.col("LOCA_ID").alias("Point"),
        pl.col("LOCA_LOCX").alias("East"),
        pl.col("LOCA_LOCY").alias("North"),
        pl.col("LOCA_LOCZ").alias("Elevation"),
        pl.col("LOCA_FDEP").alias("Hole depth"),
    )
    return out.join(span.rename({"LOCA_ID": "Point"}), on="Point", how="left").sort("Point")


def averages_table(data: dict[str, pl.DataFrame]) -> pl.DataFrame:
    """Per geology unit, weathering classes weighted by their logged thickness in the unit
    (the legacy DAX measures UCSavg / Eavg, verified 2026-12-07):

        strength = ROUND(sum_c ROUND(mean_c, 1) * w_c, 1)    (tensile strength, UCS)
        E50      = ROUND(1 / sum_c (w_c / mean_c), 0)        (harmonic: layers in series)

    w_c = thickness of class c in the unit / thickness of the unit (WETH). Only classes with
    both tests and thickness count; a unit where none has both is left out."""
    weights = data["WETH"].group_by("GEOL_LEG_C", "WETH_WETH_C").agg(pl.col("Layer_Thickness").sum().alias("t"))
    # classes without thickness dropped first: in a unit with none, w would be 0 / 0 = NaN, and NaN > 0 in polars
    weights = weights.filter(pl.col("t") > 0).with_columns(
        (pl.col("t") / pl.col("t").sum().over("GEOL_LEG_C")).alias("w")
    )

    def weighted(df: pl.DataFrame, value: str, name: str, harmonic: bool) -> pl.DataFrame:
        means = (
            df.filter(pl.col(value).is_not_null())
            .group_by("GEOL_LEG_C", "WETH_WETH_C")
            .agg(pl.col(value).mean().alias("m"))
        )
        terms = means.join(weights, on=["GEOL_LEG_C", "WETH_WETH_C"])
        if harmonic:
            agg, decimals = 1 / (pl.col("w") / pl.col("m")).sum(), 0
        else:
            terms = terms.with_columns(excel_round(pl.col("m"), 1))
            agg, decimals = (pl.col("m") * pl.col("w")).sum(), 1
        out = terms.group_by("GEOL_LEG_C").agg(agg.alias(name))
        return out.with_columns(excel_round(pl.col(name), decimals))  # rounded after the aggregation

    yng = data["RUCS_YNG"]
    parts = [
        weighted(data["RTEN"], "RTEN_TENS", "Tensile strength (MPa)", False),
        weighted(data["RUCS_WETH"], "RUCS_UCS", "UCS (MPa)", False),
        weighted(yng.filter(pl.col("TYPE") == "End plates"), "RUCS_E50", "E50 end plates (MPa)", True),
        weighted(yng.filter(pl.col("TYPE") == "Strain gauges"), "RUCS_E50", "E50 strain gauges (MPa)", True),
    ]
    out = parts[0]
    for p in parts[1:]:
        out = out.join(p, on="GEOL_LEG_C", how="full", coalesce=True)
    return _sort_groups(out, ["GEOL_LEG_C"]).rename({"GEOL_LEG_C": "Geology"})


def build_table(
    spec: TableSpec, data: dict[str, pl.DataFrame], raw: dict[str, pl.DataFrame], locations=None, geology=None
) -> pl.DataFrame:
    if spec.kind == "stats":
        p = spec.params
        depth_order = geology_by_depth(raw["GEOL"]) if p.get("geology_order") == "depth" else None
        return stats_table(
            data[spec.dataset], p["value"], p["by"], p.get("unit", ""), p.get("where"), p.get("decimals"), depth_order
        )
    if spec.kind == "summary":
        p = spec.params
        df, unit = data[spec.dataset], p["unit"]
        if p.get("kpa_if_soft"):
            df, unit = in_kpa_if_soft(df, p["value"])
        decimals = p["decimals"] if "decimals" in p else DECIMALS[unit]
        return summary_table(df, p["value"], unit, decimals, geology_by_depth(raw["GEOL"]))
    if spec.kind == "fractions":
        return fractions_table(data[spec.dataset], spec.params["columns"])
    if spec.kind == "fractions_compact":
        return fractions_compact_table(data[spec.dataset], spec.params["columns"], geology_by_depth(raw["GEOL"]))
    if spec.kind == "thickness":
        return thickness_table(data[spec.dataset], spec.params["cls"], spec.params["classes"])
    if spec.kind == "points":
        loca = raw["LOCA"] if locations is None else raw["LOCA"].filter(pl.col("LOCA_ID").is_in(list(locations)))
        return points_table(loca, raw["GEOL"], geology)
    if spec.kind == "averages":
        return averages_table(data)
    raise ValueError(spec.kind)
