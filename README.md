# plottool

Generates geotechnical figures and tables for reports, straight from the gINT SQL
database (read-only). Replaces the Excel/VBA tool `gINT_Plotting_Tool_v3.11.xlsm`.

## Getting started

Requires [uv](https://docs.astral.sh/uv/). uv installs the right Python version itself.

```
uv sync                      # install everything
uv run plottool demo-db      # create data/demo.sqlite with synthetic data
uv run plottool render       # figures -> out/DEMO-001/
uv run pytest                # run the tests
uv run ruff check            # lint (settings in pyproject.toml)
```

## Working from export files (first step, before the server)

Until the tool runs on the server against the gINT database, it reads the AGS export workbook
(.xlsx, one sheet per AGS group) that the conversion tool makes, the same file the legacy tool imports:

```
uv run plottool serve                                # web app: upload the export .xlsx in the side panel
uv run plottool render --file path\to\export.xlsx    # figures + tables.xlsx -> out/<project>/
```

Without `--db`, the web app works on uploaded files only; with `--db` it offers both. Each upload is
checked (missing sheets/columns, cells that aren't numbers, rows without LOCA_ID) and the result is
shown before you make figures. Uploads are kept in a temp folder only, deleted when they expire
(10 newest kept) or the app stops. The web app remembers the ticked figures, tables and filters per
project in the browser.

## Your own axes

Every figure has the axes of its legacy chart (log scales, reversed axes); only the grain size and
plasticity charts keep its fixed limits, the others scale to their data. For the scatter plots,
the plasticity chart and the grain size curves you can set them yourself: limits (a number, or
`auto` to fit the data) and log or linear scale.

- Web app: "Axes" under the figure. The figure is drawn again; the settings are remembered per
  project in the browser and used again on the next run. "Back to the legacy axes" undoes them.
- Command line: `plottool render --axes my-axes.json`, with settings per figure name, e.g.
  `{"ucs_bden": {"y_axis": {"min": 1, "max": "auto", "log": true}}}`.

The rules (`figures/excel.py`, `with_axes`): a limit you leave out stays as in the legacy chart; a
limit you set also drops the legacy tick step; changing the scale drops the legacy limits too.

Benchmark (times each stage and logs memory):

```
uv run plottool demo-db data/bench.sqlite --size large
uv run python bench/benchmark.py --db sqlite:///data/bench.sqlite --workers 1 2 3
```

## Matching the legacy Excel tool

The tool reproduces the legacy tool's figures and tables. The rules it follows, and where it
differs on purpose (legacy bugs it doesn't copy), are in `docs/legacy/rules.md`; how they were
found and checked in `docs/legacy/history.md`. The scripts that run the legacy tool and compare
it with this one are in `tools/legacy/` (see `tools/legacy/README.md`).

## Mutation testing

The calculations and tables (`calc/datasets.py`, `tables/stats.py`) are mutation tested with
[cosmic-ray](https://cosmic-ray.readthedocs.io), against the unit tests and the legacy-rule property tests:

```
uv run python tools/mutation.py init --workers 4   # once (again with --fresh after code changes)
uv run python tools/mutation.py run                # run / resume; Ctrl+C or shut down any time
uv run python tools/mutation.py report             # summary; surviving mutants in out/mutation/report.html
```

It works in copies of the code under `out/mutation/`, so this repo is never mutated, and `run` resumes
where it stopped.

## How the code is organised

```
src/plottool/
  data/db.py           read-only connection and query() -> Polars DataFrame
  data/queries.py      ALL SQL lives here (one query per AGS group)
  calc/datasets.py     the legacy import rules: Level, geology/weathering at depth, flint,
                       level bands, end plates/strain gauges, bulk/dry, core loss; filters
  config/styles.json   colours/symbols per geology code etc. (from the legacy Settings sheet)
  figures/catalog.py   EVERY figure, as a list of FigureSpec (data, x, y, colour-by, legacy chart),
                       and the kinds of figure (FigureType)
  figures/scatter.py   the category scatter used by most figures (+ plasticity chart)
  figures/special.py   grain size curves, weathering distributions
  figures/excel.py     each figure's axes, titles, decorations from its legacy chart (config/chart_formats.json)
  figures/style.py     shared look: fonts, sizes in cm, Danish decimal comma
  tables/stats.py      EVERY table, as a list of TableSpec; statistics with P5/P40/P95
  tables/export.py     tables -> Excel
  export.py            Figure -> SVG/PNG/PDF bytes
  report.py            one run: load -> calculate -> filter -> figure jobs / tables -> render
  web/                 FastAPI app, templates, CSS
  cli.py               command line
  demo_data.py         synthetic database and AGS export for development
docs/legacy/           the legacy tool: inventory.md (what it does), rules.md (what this tool
                       copies), history.md (the comparisons)
bench/                 benchmark
tools/mutation.py      mutation testing
tools/legacy/          run the legacy Excel tool and compare it with this tool (not part of the program)
tests/                 tests (synthetic data only)
```

The web app (FastAPI + htmx) is a thin layer on top of `report.py`; nothing in the core
knows about the web.

## Rules

- **Never write to the database.** On the server, use a login with SELECT rights only.
  `db.query()` also refuses anything but a single SELECT.
- **No real project data in git**, in tests or in screenshots. `data/` and `out/` are ignored.
  Develop against `demo_data.py`.
- Use `matplotlib.figure.Figure` (via `style.new_figure`), not `pyplot`.
- Parameters in SQL go through `?` placeholders, never string formatting.

## Adding a new figure type

Most figures are a parameter against level/depth or another parameter, coloured by a
category: add one `FigureSpec` line to `figures/catalog.py`. Its axes, titles and log scales
come from the legacy chart it names (`config/chart_formats.json`).

For a new kind of figure: write a function in `figures/` that takes a DataFrame and returns
a `Figure` (start from `excel.ExcelChart`), add a `FigureType` for it to `catalog.TYPES`
(the function, the columns it needs, whether the legacy chart is drawn from a data sheet, whether
the user can set its axes: pass `axes` on to `ExcelChart`),
and use its name as `kind` in the catalog. New data: add the AGS
group to `data/queries.py` and, if needed, a dataset in `calc/datasets.py`.

## Status

- All 43 charts and 21 tables of the legacy tool are reproduced (see `docs/legacy/inventory.md`).
- The real gINT SQL schema has not been mapped yet; when it is, only `data/queries.py` changes.
- SQL Server connection (`mssql://`, pyodbc) is added when the tool moves to the server.
- The web app keeps runs and uploads in its own memory, so it must run as one process
  (`plottool serve` does; figures are still drawn in parallel by its worker pool). Don't start
  it with several uvicorn workers or behind a load balancer without moving that state first.
