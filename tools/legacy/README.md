# Comparing with the legacy Excel tool

Scripts that run the legacy Excel tool (`gINT_Plotting_Tool_v3.11.xlsm`) and compare its output
with this tool. They are not part of the program: they use it, but nothing in `src/` depends on
them. The rules this tool follows are in `docs/legacy/rules.md`, the record of the comparisons in
`docs/legacy/history.md`.

| Script | What it does |
|---|---|
| `legacy_export.py` | writes an export the legacy tool can import (the plain export plus the sheets and columns its import needs; legacy bugs 5 and 6) |
| `legacy_run.py` | runs the legacy tool on an export, in its own Excel instance, and reads back every chart, pivot and imported table |
| `legacy_compare.py` | compares a legacy run with this tool, point by point; documented legacy bugs are reported as `KNOWN` |
| `hypothesis_exports.py` | writes random exports from the test strategy (`tests/strategies.py`) |
| `legacy_batch.py` | runs and compares many exports at once, one Excel instance each |
| `legacy_chart_format.py`, `build_chart_formats.py` | read the legacy charts' formatting from the workbook into `src/plottool/config/chart_formats.json` |
| `compare_figures.py` | every legacy chart next to the new figure, as an HTML page |
| `na_diagnose.py` | why rows of an export get geology "NA", in this tool and in the legacy import; prints counts only, so the output can be shared |

All except `na_diagnose.py` need Windows with Excel (and `--with pywin32` where shown).
The legacy workbook is only ever opened as a copy; the original is never changed.

## One export

The legacy run takes 5-40 minutes, mostly its import and Data Model refresh:

```
uv run python tools/legacy/legacy_export.py data/legacy-export.xlsx
uv run --with pywin32 python tools/legacy/legacy_run.py path\to\gINT_Plotting_Tool_v3.11.xlsm data/legacy-export.xlsx out/legacy
uv run python tools/legacy/legacy_compare.py data/legacy-export.xlsx out/legacy
```

`legacy_run.py` works on a copy of the workbook and answers the macros' error dialogs itself
(logged in `dialogs.json`), so it can run unattended. Add `single` after the output folder to
time it the way a user works (one import of everything, no extra refresh).

The automated runs can't press "Apply filter" (legacy bug 7), so their charts keep the rows with
geology / weathering NA; the comparison draws the new figures the same way
(`report.figure_jobs(..., legacy_filter=False)`).

## Many random exports

One Excel instance per export, about 1-1.5 GB each:

```
uv run python tools/legacy/hypothesis_exports.py data/hypothesis 8
uv run --with pywin32 python tools/legacy/legacy_batch.py path\to\gINT_Plotting_Tool_v3.11.xlsm data/hypothesis/*.xlsx --workers 8
```

Each export gets `out/legacy-<name>/comparison.txt`; the summary is in `out/legacy-batch-summary.txt`.
The batch can be stopped (or the computer shut down) at any time: run the same command again and it
goes on with the exports Excel hasn't finished. Every comparison is done again with the current code
(`--compare-only` does just that, without Excel). The comparison checks the legacy tool's imported
tables (its derived columns), every chart (incl. the induration bar charts and the legends) and
every pivot, and reports each documented legacy bug as `KNOWN`; the last line counts the
unexplained differences.

## Chart formatting and side-by-side images

The figures show the legacy charts' axes, titles and decorations from
`src/plottool/config/chart_formats.json`, read from the workbook with `legacy_chart_format.py` and
converted by `build_chart_formats.py`. To see every legacy chart next to the new figure:

```
uv run python tools/legacy/compare_figures.py data/legacy-export.xlsx out/legacy-format out/compare
```

then open `out/compare/index.html`.

## A real export

To see why rows get geology "NA" without sharing the file:

```
uv run python tools/legacy/na_diagnose.py path\to\export.xlsx
```
