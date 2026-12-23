"""Build the datasets the figures and tables use, from the raw AGS groups.

This reproduces what the legacy tool's import macro did (modImportData.bas):
every row gets Depth, Elevation, Level, the geology code and weathering class at its depth,
WETH_GEOL, a level band (LVL_CAT) and a LEGEND, plus a few group-specific adjustments.
See docs/legacy/rules.md.
"""

from itertools import pairwise

import polars as pl

from ..figures.styles import config

# dataset -> (source group, depth column, "Soil"/"Rock"/"Other")
DATASETS = {
    "LNMC": ("LNMC", "SPEC_DPTH", "Soil"),
    "LLPL": ("LLPL", "SPEC_DPTH", "Soil"),
    "GRAG": ("GRAG", "SPEC_DPTH", "Soil"),
    "GRAT": ("GRAT", "SPEC_DPTH", "Soil"),
    "ISPT": ("ISPT", "ISPT_TOP", "Soil"),
    "IVAN": ("IVAN", "IVAN_DPTH", "Soil"),
    "RUCS_WETH": ("RUCS", "SPEC_DPTH", "Rock"),
    "RUCS_GEO": ("RUCS", "SPEC_DPTH", "Rock"),
    "RUCS_YNG": ("RUCS", "SPEC_DPTH", "Rock"),
    "RUCS_DEN": ("RUCS", "SPEC_DPTH", "Rock"),
    "RWCO": ("RWCO", "SPEC_DPTH", "Rock"),
    "RDEN": ("RDEN", "SPEC_DPTH", "Rock"),
    "RDEN_DEN": ("RDEN", "SPEC_DPTH", "Rock"),
    "RTEN": ("RTEN", "SPEC_DPTH", "Rock"),
    "IDEN": ("IDEN", "IDEN_DPTH", "Rock"),
    "CORE": ("CORE", "CORE_TOP", "Rock"),
    "FRAC": ("FRAC", "FRAC_FROM", "Rock"),
    "WETH": ("WETH", "WETH_TOP", "Other"),
    "WETH_CL": ("WETH", "WETH_TOP", "Other"),
    "WETH_CL_WHOLE": ("WETH", "WETH_TOP", "Other"),  # the tool's own: WETH_CL with whole intervals, not sliced
}

SLICE_M = 0.05  # legacy splits the WETH_CL intervals (not WETH) into 5 cm slices


def fix_flint(geol: pl.DataFrame, flint: str, column: str = "GEOL_GEOL") -> pl.DataFrame:
    """A flint layer gets the value of the next non-flint layer below it appended: 'FLINT (BZ)'.

    The legacy macro (fncFindFlint) does this on column 5 of the GEOL sheet, which in the
    AGS 4.1 export is GEOL_GEOL; the legend code used in the charts (GEOL_LEG) is unchanged."""
    geol = geol.sort("LOCA_ID", "GEOL_TOP")
    next_value = pl.when(pl.col(column) != flint).then(pl.col(column)).backward_fill().shift(-1).over("LOCA_ID")
    return geol.with_columns(
        pl.when((pl.col(column) == flint) & next_value.is_not_null())
        .then(pl.lit(flint) + " (" + next_value + ")")
        .otherwise(pl.col(column))
        .alias(column)
    )


def interval_lookup(df: pl.DataFrame, layers: pl.DataFrame, top: str, base: str, values: list[str]) -> pl.DataFrame:
    """For each row, take `values` from the layer of the same location with top <= Depth <= base.

    Where two layers touch, the deeper one wins (as in the legacy macro)."""
    right = (
        layers.select(
            "LOCA_ID",
            pl.col(top).cast(pl.Float64).alias("_top"),
            pl.col(base).cast(pl.Float64).alias("_base"),
            *values,
        )
        .drop_nulls("_top")
        .sort("_top")
    )
    left = df.with_row_index("_row").with_columns(pl.col("Depth").cast(pl.Float64))
    has_depth = left.filter(pl.col("Depth").is_not_null()).sort("Depth")
    joined = has_depth.join_asof(
        right, left_on="Depth", right_on="_top", by="LOCA_ID", strategy="backward", check_sortedness=False
    )  # both sides are sorted on the key above
    inside = pl.col("Depth") <= pl.col("_base")
    joined = joined.with_columns(pl.when(inside).then(pl.col(v)).otherwise(None).alias(v) for v in values)
    no_depth = left.filter(pl.col("Depth").is_null()).with_columns(
        pl.lit(None, dtype=right.schema[v]).alias(v) for v in values
    )
    return pl.concat([joined.drop("_top", "_base"), no_depth], how="diagonal").sort("_row").drop("_row")


def level_category(level: pl.Expr, bands: list[float]) -> pl.Expr:
    """Level band label from descending band limits, e.g. [6, 4, 2] -> '6 to 4', '4 to 2', '> 6', '< 2'."""
    if not bands:
        return pl.lit(None, dtype=pl.String)
    fmt = lambda v: f"{v:g}".replace("-", "−")  # noqa: E731
    expr = pl.when(level > bands[0]).then(pl.lit(f"> {fmt(bands[0])}"))
    for hi, lo in pairwise(bands):
        expr = expr.when((level <= hi) & (level > lo)).then(pl.lit(f"{fmt(hi)} to {fmt(lo)}"))
    return expr.otherwise(pl.lit(f"< {fmt(bands[-1])}"))


def enrich(
    df: pl.DataFrame,
    depth_col: str,
    loca: pl.DataFrame,
    geol: pl.DataFrame,
    weth: pl.DataFrame,
    bands: list[float] | None = None,
) -> pl.DataFrame:
    df = df.rename({depth_col: "Depth"}).join(
        loca.select("LOCA_ID", pl.col("LOCA_LOCZ").alias("Elevation")), on="LOCA_ID", how="left"
    )
    df = df.with_columns((pl.col("Elevation") - pl.col("Depth")).alias("Level"))
    df = interval_lookup(df, geol, "GEOL_TOP", "GEOL_BASE", ["GEOL_LEG_C"])
    weth_c = weth.with_columns(("H" + pl.col("WETH_WETH").cast(pl.String)).alias("WETH_WETH_C"))
    df = interval_lookup(df, weth_c, "WETH_TOP", "WETH_BASE", ["WETH_WETH_C"])
    df = df.with_columns(pl.col("GEOL_LEG_C").fill_null("NA"), pl.col("WETH_WETH_C").fill_null("NA"))
    return df.with_columns(
        (pl.col("WETH_WETH_C") + " - " + pl.col("GEOL_LEG_C")).alias("WETH_GEOL"),
        level_category(pl.col("Level"), bands or []).alias("LVL_CAT"),
        # rounded down, as the legacy VBA Int() (−6.3 -> −7), seen in the legacy tool's own tables
        pl.col("Level").floor().cast(pl.Int64, strict=False).alias("Level_ID"),
        pl.col("Depth").floor().cast(pl.Int64, strict=False).alias("Depth_ID"),
    )


def _stack(df: pl.DataFrame, value: str, kinds: dict[str, str]) -> pl.DataFrame:
    """One copy of the rows per kind, with `value` taken from that kind's column."""
    return pl.concat(
        [df.with_columns(pl.lit(kind).alias("TYPE"), pl.col(col).alias(value)) for kind, col in kinds.items()]
    )


def with_core_loss(weth: pl.DataFrame) -> pl.DataFrame:
    """Gaps between weathering intervals in the same location become core loss, class 0."""
    w = weth.sort("LOCA_ID", "WETH_TOP")
    prev_base = pl.col("WETH_BASE").shift(1).over("LOCA_ID")
    gaps = (
        w.with_columns(prev_base.alias("_prev"))
        .filter(pl.col("_prev") < pl.col("WETH_TOP"))
        .select(
            "LOCA_ID",
            pl.col("_prev").alias("WETH_TOP"),
            pl.col("WETH_TOP").alias("WETH_BASE"),
            pl.lit(0, dtype=w.schema["WETH_WETH"]).alias("WETH_WETH"),
        )
    )
    return pl.concat([w, gaps], how="diagonal").sort("LOCA_ID", "WETH_TOP")


def slice_intervals(df: pl.DataFrame, top: str, base: str, step: float = SLICE_M) -> pl.DataFrame:
    """Split each interval into slices of `step` m (the last slice may be shorter)."""
    # rounded first, as the legacy loop does (Round(..., 4)): (0.55 - 0.5) / 0.05 is 1.0000000000000009
    n = ((pl.col(base) - pl.col(top)) / step).round(9).ceil().cast(pl.Int64).clip(lower_bound=1)
    out = df.with_columns(pl.int_ranges(0, n).alias("_i")).explode("_i")
    start = pl.col(top) + pl.col("_i") * step
    return out.with_columns(
        start.alias(top),
        pl.min_horizontal(start + step, pl.col(base)).alias(base),
    ).drop("_i")


def build(raw: dict[str, pl.DataFrame]) -> dict[str, pl.DataFrame]:
    """raw AGS groups -> the legacy datasets (keys of DATASETS)."""
    cfg = config()
    loca = raw["LOCA"]
    # The legend code used everywhere is GEOL_LEG (the legacy tool called it GEOL_LEG_C)
    geol = fix_flint(raw["GEOL"], cfg["flint_description"]).with_columns(pl.col("GEOL_LEG").alias("GEOL_LEG_C"))
    weth = raw["WETH"]
    bands = cfg["level_categories"]

    def make(name, df=None):
        group, depth_col, _ = DATASETS[name]
        source = raw[group] if df is None else df
        return enrich(source, depth_col, loca, geol, weth, bands.get(group))

    out = {
        name: make(name)
        for name in (
            "LNMC",
            "LLPL",
            "GRAG",
            "GRAT",
            "ISPT",
            "IVAN",
            "RUCS_WETH",
            "RUCS_GEO",
            "RWCO",
            "RDEN",
            "IDEN",
            "CORE",
        )
    }
    out["GRAG"] = out["GRAG"].with_columns((pl.col("GEOL_LEG_C") + "#" + pl.col("SAMP_ID")).alias("LEGEND"))
    out["GRAT"] = out["GRAT"].with_columns((pl.col("GEOL_LEG_C") + "#" + pl.col("SAMP_ID")).alias("LEGEND"))
    out["IDEN"] = out["IDEN"].with_columns((pl.col("LOCA_ID") + " - " + pl.col("GEOL_LEG_C")).alias("LEGEND"))

    yng = _stack(raw["RUCS"], "RUCS_E50", {"End plates": "RUCS_LRE50", "Strain gauges": "RUCS_SRE50"})
    yng = yng.with_columns(
        pl.when(pl.col("TYPE") == "End plates")
        .then(pl.col("RUCS_LSTR"))
        .otherwise(pl.col("RUCS_SSTR"))
        .alias("RUCS_STR")
    )
    out["RUCS_YNG"] = make("RUCS_YNG", yng).with_columns((pl.col("WETH_GEOL") + " - " + pl.col("TYPE")).alias("LEGEND"))
    for name, group, kinds in (
        ("RUCS_DEN", "RUCS", {"Bulk": "RUCS_BUW", "Dry": "RUCS_DUW"}),
        ("RDEN_DEN", "RDEN", {"Bulk": "RDEN_BUW", "Dry": "RDEN_DUW"}),
    ):
        out[name] = make(name, _stack(raw[group], "DUW_BUW", kinds)).with_columns(
            (pl.col("GEOL_LEG_C") + " - " + pl.col("TYPE")).alias("LEGEND")
        )
    out["RTEN"] = make("RTEN").with_columns(pl.col("RTEN_BDEN").alias("Bulk_Density"))

    out["FRAC"] = make("FRAC").with_columns(
        (pl.col("FRAC_TO") - pl.col("Depth")).alias("Layer_Thickness"),
        ("FI" + pl.col("FRAC_FI").cast(pl.String)).alias("FI_CLASS"),
    )
    # As in the legacy import: WETH keeps whole intervals (each counted under the geology at its
    # top, for the distributions and the weights of the averages table); WETH_CL is sliced.
    # WETH_CL_WHOLE (one point per interval, incl. core loss) is the tool's own.
    with_cl = with_core_loss(weth)
    for name, source in (
        ("WETH", weth),
        ("WETH_CL", slice_intervals(with_cl, "WETH_TOP", "WETH_BASE")),
        ("WETH_CL_WHOLE", with_cl),
    ):
        df = make(name, source).with_columns(
            ("H" + pl.col("WETH_WETH").cast(pl.String)).alias("WETH_WETH_C"),  # own class, not a lookup
            (pl.col("WETH_BASE") - pl.col("Depth")).alias("Layer_Thickness"),
        )
        out[name] = df.with_columns(
            (pl.col("WETH_WETH_C") + " - " + pl.col("GEOL_LEG_C")).alias("WETH_GEOL"),
            (pl.col("Level") - pl.col("Layer_Thickness") / 2).alias("Level_Mid"),  # the level halfway down
        )
    return out


def legacy_chart_rows(name: str, df: pl.DataFrame) -> pl.DataFrame:
    """The rows a legacy chart drawn from a data sheet shows after "Apply filter" (proApplyFilters).

    The slicers filter every data sheet to their items, also with nothing deselected (GetSelected
    then returns all items, not "All"), and the geology and weathering slicers list only the codes
    in GEOL and WETH, never "NA". So rows with geology NA (Soil and Rock sheets) or weathering NA
    (Rock sheets) are hidden, and Excel charts skip hidden rows. The pivot charts and tables come
    from the Data Model and keep them."""
    kind = DATASETS[name][2]
    if kind == "Other":
        return df
    cond = pl.col("GEOL_LEG_C") != "NA"
    if kind == "Rock":
        cond &= pl.col("WETH_WETH_C") != "NA"
    return df.filter(cond)


def apply_filters(
    datasets: dict[str, pl.DataFrame], locations=None, geology=None, weathering=None
) -> dict[str, pl.DataFrame]:
    """The legacy slicers: soil datasets ignore the weathering filter; WETH/WETH_CL ignore
    both geology and weathering (as 'Other' in the legacy tool)."""
    out = {}
    for name, df in datasets.items():
        kind = DATASETS[name][2]
        cond = pl.lit(True)
        if locations is not None:
            cond &= pl.col("LOCA_ID").is_in(list(locations))
        if geology is not None and kind != "Other":
            base_code = pl.col("GEOL_LEG_C").str.replace(r" \(.*\)$", "")  # "FLINT (BZ)" -> "FLINT"
            cond &= base_code.is_in(list(geology))
        if weathering is not None and kind == "Rock":
            cond &= pl.col("WETH_WETH_C").is_in(list(weathering))
        out[name] = df.filter(cond)
    return out
