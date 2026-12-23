"""Check what a scatter-type figure or the grain size chart (PSD) shows, from an AGS export workbook:
every row of the figure's dataset gets one status, "plotted" or the first reason it is not drawn, in
this order (a PSD row is one point of a sample's curve, GRAT_PERP against GRAT_SIZE):

    borehole excluded, geology excluded       --exclude-boreholes / --exclude-geology
    geology NA, weathering NA                 hidden as by the legacy charts (datasets.legacy_chart_rows)
    no <x>, no <y>                            a coordinate is missing
    <col> <= 0 on log axis                    can't be drawn on the log axis
    no <category>                             no legend entry
    outside axis limits                       hidden by the fixed axis limits (plasticity chart, PSD)

The summary has one row per figure and legend entry (after a row naming the export sheet the figure's
data comes from, and with a TOTAL per figure): curves = PSD samples
with a point shown; rows = rows of the dataset with that entry, before any filter; points = points of
the figure's series, hidden ones included; shown = markers (PSD: curve points) visible in the figure
(the "plotted" rows); then the count of each other status. The .xlsx also has one sheet per figure
listing every row with its status. Rows hidden for a reason in the data (everything but plotted and
the exclusions) are highlighted in yellow, as are the summary rows that have any.

Usage: uv run python tools/figure_counts.py EXPORT.xlsx FIGURE_ID [FIGURE_ID ...]
           [--exclude-geology CODE ...] [--exclude-boreholes ID ...] [--out counts.xlsx|counts.csv]
       uv run python tools/figure_counts.py EXPORT.xlsx --list
"""

import argparse
import sys
from pathlib import Path

import polars as pl

from plottool import report
from plottool.calc import datasets as ds
from plottool.data import queries
from plottool.data.db import connection
from plottool.figures import catalog, styles
from plottool.figures.excel import ExcelChart
from plottool.figures.scatter import _numbers
from plottool.tables.export import to_xlsx

KINDS = ("scatter", "plasticity", "grain_size")  # figures.scatter.category_scatter, figures.special.grain_size
SUPPORTED = sorted(
    (spec for spec in catalog.FIGURES if spec.kind in KINDS), key=lambda spec: catalog.SECTIONS.index(spec.section)
)  # grouped by section, in catalog order
PLOTTED = "plotted"
CHOSEN = ("borehole excluded", "geology excluded")  # left out by the user's own ticks, not a data issue
COUNTS = ("figure", "entry", "curves", "points", "shown", "rows")  # summary columns that aren't statuses
ROW_COLUMNS = [
    "LOCA_ID",
    "Depth",
    "Level",
    "SAMP_ID",
    "SAMP_REF",
    "SAMP_TOP",
    "SPEC_REF",
    "SPEC_DPTH",
    "GEOL_LEG_C",
    "WETH_WETH_C",
    "LEGEND",
]


def plotted_columns(job: report.FigureJob) -> tuple[str, str, str]:
    """x, y and legend entry of a figure; the grain size chart has them fixed, not in its params."""
    if catalog.BY_ID[job.spec_id].kind == "grain_size":
        return "GRAT_SIZE", "GRAT_PERP", "GEOL_LEG_C"
    return job.kwargs["x"], job.kwargs["y"], job.kwargs["category"]


def row_status(data, job: report.FigureJob, locations=None, geology=None) -> tuple[pl.DataFrame, list[str]]:
    """Every row of the job's unfiltered dataset with its status, and the statuses in check order.
    The rows passing the filters must be exactly job.df: the figure's own rows."""
    spec = catalog.BY_ID[job.spec_id]
    x, y, category = plotted_columns(job)
    rest = data[spec.dataset].with_row_index("_row")
    dropped, order = [], []

    def keep(kept: pl.DataFrame, status: pl.Expr, names: list[str]) -> pl.DataFrame:
        dropped.append(rest.join(kept, on="_row", how="anti").with_columns(status=status))
        order.extend(names)
        return kept

    one = lambda **kw: ds.apply_filters({spec.dataset: rest}, **kw)[spec.dataset]  # noqa: E731
    if locations is not None:
        rest = keep(one(locations=locations), pl.lit("borehole excluded"), ["borehole excluded"])
    if geology is not None:
        rest = keep(one(geology=geology), pl.lit("geology excluded"), ["geology excluded"])
    if spec.type.from_sheet:  # as report.figure_jobs
        na_geology = pl.col("GEOL_LEG_C").is_null() | (pl.col("GEOL_LEG_C") == "NA")
        rest = keep(
            ds.legacy_chart_rows(spec.dataset, rest),
            pl.when(na_geology).then(pl.lit("geology NA")).otherwise(pl.lit("weathering NA")),
            ["geology NA", "weathering NA"],
        )
    if not rest.select(job.df.columns).equals(job.df):
        raise RuntimeError(f"{job.name}: the filtered rows differ from the figure's rows")

    # as the draw function: the axes are scaled over the rows that reach the figure
    chart = ExcelChart(job.kwargs["legacy"], axes=job.kwargs.get("axes"))
    xlog, ylog = chart.fmt["x_axis"].get("log", False), chart.fmt["y_axis"].get("log", False)
    if spec.kind == "grain_size":  # special.grain_size: over the curve points only
        drawn = rest.drop_nulls([x, y]).filter(pl.col(x) > 0)
        chart.setup_axes(drawn[x].to_list(), drawn[y].to_list())
    else:
        chart.setup_axes(_numbers(rest, x, xlog), _numbers(rest, y, ylog))
    inside = pl.Series(
        chart.inside(rest[x].cast(pl.Float64).fill_null(float("nan")), rest[y].cast(pl.Float64).fill_null(float("nan")))
    )
    checks = [(pl.col(x).is_null(), f"no {x}"), (pl.col(y).is_null(), f"no {y}")]
    checks += [(pl.col(c) <= 0, f"{c} <= 0 on log axis") for c, log in ((x, xlog), (y, ylog)) if log]
    checks += [(pl.col(category).is_null(), f"no {category}"), (~pl.lit(inside), "outside axis limits")]
    status = pl.when(checks[0][0]).then(pl.lit(checks[0][1]))
    for cond, name in checks[1:]:
        status = status.when(cond).then(pl.lit(name))
    rest = rest.with_columns(status=status.otherwise(pl.lit(PLOTTED)))
    order += [name for _, name in checks]
    rows = pl.concat([*dropped, rest], how="vertical_relaxed").sort("_row").drop("_row")
    return rows, order


def summary(name: str, rows: pl.DataFrame, category: str, order: list[str], per_sample=False) -> list[dict]:
    """per_sample: the rows are curve points, one curve per LEGEND (PSD), also counted as curves."""
    out = []
    entries = styles.order_categories(category, rows[category].unique().to_list())
    for entry in [*entries, None] if rows[category].null_count() else entries:
        part = rows.filter(pl.col(category).eq_missing(entry))
        n = part["status"].value_counts()
        n = dict(zip(n["status"], n["count"], strict=True))
        curves = {"curves": part.filter(pl.col("status") == PLOTTED)["LEGEND"].n_unique()} if per_sample else {}
        out.append(
            {
                "figure": name,
                "entry": "(none)" if entry is None else str(entry),
                **curves,
                "points": n.get(PLOTTED, 0) + n.get("outside axis limits", 0),
                "shown": n.get(PLOTTED, 0),
                "rows": part.height,
                **{s: n.get(s, 0) for s in order},
            }
        )
    total = {k: sum(r[k] for r in out) for k in out[0] if k not in ("figure", "entry")} if out else {}
    return [*out, {"figure": name, "entry": "TOTAL", **total}]


def row_sheet(rows: pl.DataFrame, job: report.FigureJob, order: list[str]) -> pl.DataFrame:
    """The rows of one figure for checking by eye: plotted first, then by status, borehole, depth."""
    x, y, category = plotted_columns(job)
    cols = ["status", *ROW_COLUMNS, category, x, y]
    rank = {s: i for i, s in enumerate([PLOTTED, *order])}
    return rows.select(list(dict.fromkeys(c for c in cols if c in rows.columns))).sort(
        pl.col("status").replace_strict(rank), "LOCA_ID", "Depth", nulls_last=True
    )


def counts(raw, figure_ids, exclude_geology=(), exclude_boreholes=(), axes=None) -> tuple[pl.DataFrame, dict]:
    """The summary table, and the row sheet of each figure by figure name. axes: the user's own axis
    settings per figure name, as report.figure_jobs."""
    data = report.calculate(raw)
    geology = boreholes = None
    if exclude_geology:
        codes = geology_codes(raw, data)
        warn_missing("geology code", exclude_geology, codes)
        geology = codes - set(exclude_geology)
    if exclude_boreholes:
        ids = set(raw["LOCA"]["LOCA_ID"].drop_nulls().to_list())
        warn_missing("borehole", exclude_boreholes, ids)
        boreholes = ids - set(exclude_boreholes)
    filtered = report.apply_filters(data, locations=boreholes, geology=geology)
    table, sheets, statuses = [], {}, []
    for job in report.figure_jobs(filtered, figure_ids, axes=axes):
        rows, order = row_status(data, job, boreholes, geology)
        table.append({"figure": job.name, "entry": f"sheet: {ds.DATASETS[catalog.BY_ID[job.spec_id].dataset][0]}"})
        table += summary(
            job.name, rows, plotted_columns(job)[2], order, per_sample=catalog.BY_ID[job.spec_id].kind == "grain_size"
        )
        sheets[job.name] = row_sheet(rows, job, order)
        statuses += [s for s in order if s not in statuses]
    statuses = [s for s in statuses if any(r.get(s) for r in table)]  # only the statuses that occur
    curves = ["curves"] if any("curves" in r for r in table) else []
    columns = ["figure", "entry", *curves, "points", "shown", "rows", *statuses]
    return pl.DataFrame(
        # the sheet rows have no counts, the other rows 0 for a status they don't have
        [{c: r.get(c, None if c == "curves" or "rows" not in r else 0) for c in columns} for r in table],
        schema={c: pl.String if c in ("figure", "entry") else pl.Int64 for c in columns},
    ), sheets


def issue_columns(table: pl.DataFrame) -> list[str]:
    """The summary's statuses that hide rows for a reason in the data (NA, missing, off the axes)."""
    return [c for c in table.columns if c not in COUNTS and c not in CHOSEN]


def highlights(table: pl.DataFrame, sheets: dict) -> dict[str, list[bool]]:
    """Per sheet of the .xlsx, the rows to highlight: summary rows with an issue, data rows not shown
    for a reason in the data."""
    issues = issue_columns(table)
    out = {
        "Summary": table.select(pl.any_horizontal(pl.col(c) > 0 for c in issues))[:, 0].to_list()
        if issues
        else [False] * table.height
    }
    for name, rows in sheets.items():
        out[name] = (~rows["status"].is_in([PLOTTED, *CHOSEN])).to_list()
    return out


def load(export: Path) -> tuple[dict[str, pl.DataFrame], pl.DataFrame]:
    """The raw AGS groups of the export workbook, and its projects (PROJ_ID, PROJ_NAME). The export's
    data sheets don't name a project, so the groups hold every row whatever the project."""
    with connection(f"xlsx:///{export}") as conn:
        projects = queries.projects(conn)
        return report.load(conn, projects["PROJ_ID"][0]), projects


def geology_codes(raw, data) -> set:
    """The GEOL_LEG codes of the export, and the base codes in the calculated datasets."""
    codes = set(raw["GEOL"]["GEOL_LEG"].drop_nulls().to_list())
    for df in data.values():
        if "GEOL_LEG_C" in df.columns:
            codes |= set(df["GEOL_LEG_C"].str.replace(r" \(.*\)$", "").drop_nulls().to_list())
    return codes


def warn_missing(what: str, excluded, present: set) -> None:
    for value in excluded:
        if value not in present:
            print(f"warning: {what} {value!r} does not occur in the export", file=sys.stderr)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Show why each row of a scatter-type or PSD figure's dataset is plotted or not."
    )
    parser.add_argument("export", type=Path, help="AGS export workbook (.xlsx)")
    parser.add_argument("figures", nargs="*", metavar="FIGURE_ID", help="figure ids (see --list)")
    parser.add_argument("--list", action="store_true", help="print the supported figure ids and exit")
    parser.add_argument("--exclude-geology", nargs="+", default=[], metavar="CODE")
    parser.add_argument("--exclude-boreholes", nargs="+", default=[], metavar="ID")
    parser.add_argument("--out", type=Path, help="write the summary to .csv, or summary and rows to .xlsx")
    args = parser.parse_args()
    if args.list:
        section = None
        for spec in SUPPORTED:
            if spec.section != section:
                if section is not None:
                    print()
                print(f"-- {spec.section}")
                section = spec.section
            print(f"{spec.id:20} {spec.title}")
        return
    if not args.figures:
        parser.error("give at least one FIGURE_ID, or --list")
    supported = {spec.id for spec in SUPPORTED}
    if bad := [f for f in args.figures if f not in supported]:
        parser.error(
            f"not a supported figure: {', '.join(bad)}. Only scatter, plasticity and PSD figures "
            "are supported; see --list"
        )
    if args.out and args.out.suffix.lower() not in (".csv", ".xlsx"):
        parser.error("--out must end in .csv or .xlsx")

    raw, _ = load(args.export)
    table, sheets = counts(raw, args.figures, args.exclude_geology, args.exclude_boreholes)
    with pl.Config(
        tbl_rows=-1,
        tbl_cols=-1,
        tbl_width_chars=1000,
        tbl_formatting="ASCII_MARKDOWN",
        tbl_hide_column_data_types=True,
        tbl_hide_dataframe_shape=True,
    ):
        print(table)
    if args.out:
        if args.out.suffix.lower() == ".csv":
            table.write_csv(args.out)
        else:
            args.out.write_bytes(to_xlsx([("Summary", table), *sheets.items()], highlight=highlights(table, sheets)))
        print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
