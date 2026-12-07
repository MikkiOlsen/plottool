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
```

Benchmark (times each stage and logs memory):

```
uv run plottool demo-db data/bench.sqlite --size large
uv run python bench/benchmark.py --db sqlite:///data/bench.sqlite --workers 1 2 3
```

## Comparing with the legacy Excel tool

Both tools can read the same synthetic AGS export, so their output can be compared exactly
(Windows with Excel only; the legacy run takes 5-40 minutes, mostly its import and Data Model refresh):

```
uv run plottool demo-export data/demo-export.xlsx
uv run --with pywin32 python tools/legacy_run.py path\to\gINT_Plotting_Tool_v3.11.xlsm data/demo-export.xlsx out/legacy
uv run python tools/legacy_compare.py data/demo-export.xlsx out/legacy
```

`legacy_run.py` works on a copy of the workbook and answers the macros' error dialogs itself
(logged in `dialogs.json`), so it can run unattended. Add `single` after the output folder to
time it the way a user works (one import of everything, no extra refresh). Results: `docs/legacy-comparison.md`.

Many random exports at once (hypothesis strategy from `tests/strategies.py`; one Excel
instance per export, about 1-1.5 GB each):

```
uv run python tools/hypothesis_exports.py data/hypothesis 8
uv run --with pywin32 python tools/legacy_batch.py path\to\gINT_Plotting_Tool_v3.11.xlsm data/hypothesis/*.xlsx --workers 8
```

Each export gets `out/legacy-<name>/comparison.txt`; the summary is in `out/legacy-batch-summary.txt`.

The figures show the legacy charts' axes, titles and decorations from `config/chart_formats.json`
(read from the workbook with `tools/legacy_chart_format.py` + `tools/build_chart_formats.py`),
in the tool's own look. To see every
legacy chart next to the new figure: `uv run python tools/compare_figures.py data/demo-export.xlsx
out/legacy-format out/compare`, then open `out/compare/index.html`.

## How the code is organised

```
src/plottool/
  data/db.py           read-only connection and query() -> Polars DataFrame
  data/queries.py      ALL SQL lives here (one query per AGS group)
  calc/datasets.py     the legacy import rules: Level, geology/weathering at depth, flint,
                       level bands, end plates/strain gauges, bulk/dry, core loss; filters
  config/styles.json   colours/symbols per geology code etc. (from the legacy Settings sheet)
  figures/catalog.py   EVERY figure, as a list of FigureSpec (data, x, y, colour-by, axes)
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
docs/legacy-inventory.md   what the old Excel tool plotted and how (the spec for this tool)
bench/                 benchmark
tools/                 run the legacy Excel tool and compare it with this tool
tests/                 tests (synthetic data only)
```

The web app (FastAPI + htmx) will be a thin layer on top of `report.py`; nothing in
the core knows about the web.

## Rules

- **Never write to the database.** On the server, use a login with SELECT rights only.
  `db.query()` also refuses anything but a single SELECT.
- **No real project data in git**, in tests or in screenshots. `data/` and `out/` are ignored.
  Develop against `demo_data.py`.
- Use `matplotlib.figure.Figure` (via `style.new_figure`), not `pyplot`.
- Parameters in SQL go through `?` placeholders, never string formatting.

## Adding a new figure type

Most figures are a parameter against level/depth or another parameter, coloured by a
category: add one `FigureSpec` line to `figures/catalog.py`. That's all.

For a new kind of figure: write a function in `figures/` that takes a DataFrame and returns
a `Figure` (start from `style.new_figure()`, finish with `style.danish_axes(ax)`), register
it in `report.MAKERS`, and use its name as `kind` in the catalog. New data: add the AGS
group to `data/queries.py` and, if needed, a dataset in `calc/datasets.py`.

## Status

- All 43 charts and 21 tables of the legacy tool are reproduced (see `docs/legacy-inventory.md`).
- The real gINT SQL schema has not been mapped yet; when it is, only `data/queries.py` changes.
- SQL Server connection (`mssql://`, pyodbc) is added when the tool moves to the server.
