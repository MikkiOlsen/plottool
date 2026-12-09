# Comparison with the legacy Excel tool

## 2026-12-08: wider comparison, known bugs classified

`tools/legacy_compare.py` now also compares the legacy tool's imported tables (`tables.json`: its
derived columns Level, Level_ID, Depth_ID, geology / weathering at depth, LVL_CAT, LEGEND, layer
thickness) row by row with the new datasets, and the induration bar charts (Chart 5/6/14/15/16/17)
bar by bar. Each documented legacy bug is recognised by its signature and reported as `KNOWN`, so
the last line counts only unexplained differences. On the eight hypothesis runs of 2026-12-07:
0 unexplained differences (a deliberate 1 cm error in Level gives 32).

Found by it: **Level_ID / Depth_ID** are rounded down in the legacy tool (VBA `Int`, −6.3 → −7), not
truncated towards zero as `docs/legacy-inventory.md` said; fixed (no figure or table used them).
`legacy_compare.py` also compared Excel's marker sizes with the converted matplotlib sizes since
2026-12-07 (40 false differences per export); fixed.

## 2026-12-07: synthetic data with every group

Input: `data/demo-export.xlsx` from `uv run plottool demo-export` (4 random boreholes plus one
hand-made edge-case borehole, every AGS group the tools use; see `demo_data.make_demo_export`).
The legacy tool (v3.11, a fresh copy for each run) imported it with its own macros and rebuilt
both dashboards (`tools/legacy_run.py`); every chart series, pivot table, Power Query and DAX
measure was read back from Excel and compared with this tool (`tools/legacy_compare.py`).

### Results

| Output | Result |
|---|---|
| 30 of 37 scatter charts (SPT, vane, moisture, plasticity, UCS ×4, RUCS/RWCO moisture, IDEN, Brazilian ×4, E50 ×6, RQD) | identical: same series, order, every point, marker, size, fill and edge colour |
| 6 density / E50 "both" charts | identical except one extra point in the legacy chart: **legacy bug 1** |
| PSD | 11 of 12 curves identical incl. line colour, weight and dash; the 12th lacks its last point in the legacy chart: **legacy bug 1** |
| 16 statistics tables (LNMC, IVAN, LLPL, SPT, GRAG, RWCO, RUCS moisture, RDEN, UCS per weathering, Brazilian, E50 ×2, RQD, IDEN, UCS / IVAN per level band) | identical values and row order, except the labels in bug 2 and the IDEN percentiles (bug 3) |
| GRAG compact table ("mean (min–max), (sd)" per unit and fraction) | identical text in every cell |
| Points, weathering distribution, fracture index distribution, averages per unit | identical values |
| Weathering distribution incl. core loss | the legacy import fails (bug 4), so there is nothing to compare |

The rules were also checked with hypothesis on ~1,000 random exports against a literal
transcription of the legacy VBA and DAX (`tests/test_legacy_rules.py`, `tests/legacy_reference.py`),
and on eight hypothesis exports run through the legacy tool itself, in parallel
(`tools/hypothesis_exports.py`, `tools/legacy_batch.py`): 63 differences in all, every one of
them a legacy bug: 1 (29: 21 scatter charts, 8 PSD curves), 2 (18, incl. 2 in band order), 3 (8)
and 4 (8); none in the new tool. The eight ran at the same time in about
38 minutes, each with its own Excel instance; the watchdog answered 16 run-time error dialogs.

### Fixed in the new tool (found by this comparison)

- **Averages per unit** (Tables_Rock PivotTable2) are not plain means. The DAX measures weight
  each weathering class by its logged thickness in the unit: strength = Σ ROUND(mean_c, 1) · w_c
  (tensile strength, UCS); E50 = 1 / Σ (w_c / mean_c) (harmonic). Tests with weathering NA get no
  weight; a unit without logged weathering is left out.
- **Rounding is per measure** (the `_Decimal` measures): SPT N 1 decimal, RQD 0, E50 0, the rest
  as before (% 1, kPa 0, MPa 1, kN/m³ 1).
- **Row order**: tables with one row per unit (the pivots with an "Index" column) order units by
  their average top depth in GEOL (Power Query `dimGEOL`), not by a fixed list; the 2026-12-04
  note below was a coincidence of that project. All other tables are alphabetical with NA last;
  level bands go from high to low; the GRAG table is per fraction, then unit.
- **WETH is not sliced**: the legacy tool counts each whole weathering interval under the geology
  at its top (per-unit distribution and the averages weights). Only WETH_CL is sliced into 5 cm.
  The new tool had sliced both; it now does the same as the legacy tool.
- An empty weathering log gave a table with an "All" row of zeros; it is now empty.
- The GRAG compact table was missing; added (`t_grag_compact`, from the DAX measure `measAverage`).

Decided 2026-12-07: keep the legacy method for weathering per geology unit (whole intervals
under the geology at their top), and keep the new level band labels ("6 to 4", "> 6").

### Legacy bugs (the new tool does not copy them)

1. **Series ranges** (`modCategorize.proCategorize`): when the alphabetically last category has
   one row, its series also takes the row above (another category's point); when the last
   category reaches the end of the table, its last row is dropped. Seen as an extra point in
   `ZZ - Dry` / `NA - ZZ - Strain gauges` and a missing 63 mm point on the last PSD curve.
2. **Level bands outside the Settings limits**: IVAN levels above 6 *and* below −6 are both
   labelled "-6 to NA"; RUCS levels above −3 are labelled " to NA". The new tool says "> 6",
   "< −6", "> −3". In-range bands are the same, written without zero padding ("6 to 4", legacy
   "06 to 04"). Geology NA is "NA" (legacy pivots show "(blank)"). The legacy pivots also sort
   the band labels as text, ignoring the minus sign, so "-02 to -04" comes before "00 to -02";
   the new tool orders bands by level, high to low.
3. **IDEN statistics**: the legacy pivot shows the 95th percentile as "Range, Min" and the 5th
   as "Range, Max".
4. **WETH_CL import** (`fncCorrectWETH`) uses column positions from the old gINT database; with an
   AGS export it reads past the last column and stops with a run-time error.
5. **The import reads sheets named after the datasets** (`RUCS_WETH`, `RUCS_GEO`, `RUCS_YNG`,
   `RUCS_DEN`, `RDEN_DEN`, `WETH_CL`), which an AGS export doesn't have: with a real export those
   charts and tables are empty. The synthetic export includes copies of those sheets.
6. **Power Queries need columns an AGS export lacks**: `factRUCS`, `factRUCS_YNG`, `factRUCS_DEN`
   type `SAMP_Depth` / `GintRecID` (old gINT database names), so with a real export every RUCS
   table (moisture, UCS, E50, averages) is empty. The synthetic export adds them to the RUCS
   copies. GRAG, FRAC and IDEN need `GRAG_VCRE`, `FRAC_REM`, `IDEN_IDEN`, standard AGS columns.
7. "Apply filter" (`ReactToSlicers`) stops with a run-time error on this data; the charts were
   rebuilt chart by chart with the macro's own steps instead. Run-time errors open a VBA dialog
   that waits for someone to press "End"; `tools/legacy_run.py` now answers them itself and logs
   the message (`dialogs.json`).

### Not compared / not in the new tool

- The Level top / base columns of the legacy points table are not in the new tool.
- Chart axis limits: the legacy charts keep fixed limits from an earlier project; the new tool
  keeps the same fixed limits (decided 2026-12-09, see below).
- Run time on this data (5 boreholes), as a user would do it (one import of every dataset except
  WETH_CL, `tools/legacy_run.py ... single`): legacy 189 s from opening the workbook to finished
  charts (167 s import and Data Model refresh, 7 s dashboards). New tool: 0.8 s for the data and
  all 22 tables, 14 s including all 43 figures written as SVG and PNG (about 5 s with 4 processes).
  So about 200x faster for data and tables, 13x (40x) end to end. The legacy import loops over
  every geology and weathering layer for each row, so it slows down faster on bigger projects.
  After the WETH_CL crash, every later legacy import took 7-8 minutes instead of seconds.

## 2026-12-07: chart content

Every figure shows what its legacy chart shows, in the tool's own matplotlib look (decided
2026-12-07: the look doesn't have to copy Excel). Taken from the legacy workbook into
`src/plottool/config/chart_formats.json` (`tools/legacy_chart_format.py`,
`tools/build_chart_formats.py`): the axes (fixed limits, major unit, log, reversed, which side
they sit on, number format), the chart and axis titles, the bar colours and the fixed
decorations (plasticity chart zones and lines, the fraction table under the grain size curves).
Decided 2026-12-09: every fixed limit of the legacy chart is kept, also where it cuts data off
(the legacy vane chart, fixed 8-20 m, hid 22 of its 28 points on the synthetic data). As in Excel,
points outside the limits are hidden and a marker on the limit is drawn whole; where only one
limit is fixed, the other is chosen from the points inside it. (From 2026-12-07 to 2026-12-09 a
fixed limit that cut data off was dropped instead.)

Found 2026-12-09 on a real export (same NA rows in both tools: LNMC 29, LLPL 1, IVAN 40; checked
with `tools/na_diagnose.py`, which prints counts only): the legacy charts never show geology "NA".
"Apply filter" (`proApplyFilters`) AutoFilters every data sheet to the slicer items, also with
nothing deselected (`GetSelected` then returns all items, not "All"), and the geology and
weathering slicers list only the codes in GEOL / WETH. So the charts drawn from data sheets
(scatter, plasticity, grain size) leave out rows with geology NA (Soil and Rock sheets) and
weathering NA (Rock sheets); the pivot charts and tables keep them. The new tool does the same
(`datasets.legacy_chart_rows`). `tools/legacy_compare.py` and `compare_figures.py` compare without
it, as the automated legacy runs can't press "Apply filter" (bug 7).

Also found 2026-12-09 (a real export: the PSD legend had "FYM, FYS, MS, TS" in the legacy tool,
"FYS, MS, TS" in the new one): a legacy chart has a series, and so a legend entry, for every
category in its rows, also one without a plottable point (e.g. samples without percent passing,
or "H2 - FLINT" on UCS vs bulk density where those tests have no density). The new tool's legends
now do the same. `tools/legacy_compare.py` used to skip empty legacy series, which hid this; it
now compares the legends too (bug 8's phantom "H - NA" entries are reported as known).
Titles are centred over the plot and the legend sits centred to the right of it. The grain size
chart is 24 x 12 cm (2:1, as the legacy chart), with its y axis title centred on 0-100 %.
Marker shapes, sizes and colours come from `styles.json` (the legacy Settings sheet); marker
sizes are converted so they draw as large as Excel's (measured on the legacy chart images).
Side-by-side images of all 43 charts:
`uv run python tools/compare_figures.py data/demo-export.xlsx out/legacy-format out/compare`
(`out/compare/index.html`).

Axis limits Excel chooses by itself were reproduced by a rule fitted to 724 axes from 11 runs of
the legacy tool: all 76 log axes and 615 of 648 linear axes (95 %) identical; the rest one
step off. Decided 2026-12-08: the scales don't have to copy Excel; where the legacy chart has no
fixed min / max / major unit, matplotlib now chooses the ticks (limits rounded out to a tick).

Not copied (legacy bugs): the phantom legend entries "H - NA" / "NA" (bug 8 below), the missing
H1 bar in Chart 5/6 (bug 9). Chart 5 / 15 show one geology unit, as in the legacy tool: the new
tool makes one per unit. Chart 17 (incl. core loss) is empty in the legacy tool (bug 4); it gets
the Office colours Excel would give its series.

8. **Phantom row**: `fncGetgINTData` sizes its array one row too large, so every imported table
   ends in an empty row; it matches the weathering table's own empty row and becomes weathering
   "H", geology "NA": a legend entry "H - NA" (or "NA") without points on many charts.
9. **Chart 5 / 6 drop H1**: the chart's data range starts one column into the pivot table.
10. **Grain size fraction table** (legacy decoration, copied as is): its limits are 0.5 / 1.5 / 6 /
    60 mm, where DS/EN ISO 14688-1 has 0.63 / 2 / 6.3 / 63 mm.

Found by the hypothesis tests on the way: a weathering interval of exactly 5 cm gave a second,
empty slice ((0.55 - 0.5) / 0.05 is 1.0000000000000009); fixed as the legacy macro does it (rounded).

## 2026-12-04: a real export (soil only)

Input: `All possible tables - Final AGS 4.1 - 2026-11-24 10.59 AGSfromGeoGIS(1).xlsx` (AGS 4.1 export
from gINT/GeoGIS; 2 points, 27 GEOL layers, 25 LNMC, 14 IVAN; the other groups are empty).

| Output | Result |
|---|---|
| Moisture content vs level / depth (S7, S8) | identical: same 6 series, order, every point, marker, size, fill and edge colour |
| Vane test vs level / depth (S4, S5) | identical: same 4 series, order, every point and style |
| LNMC statistics (PivotTable1) | identical values and row order |
| IVAN statistics (PivotTable5) | identical values and row order |

- "Range, Min" / "Conservative Mean" / "Range, Max" are the 5th / 40th / 95th percentiles
  (PERCENTILE.INC); St. Dev is the sample standard deviation. Mean, St. Dev and percentiles are
  rounded with Excel rounding; Min/Max are not rounded.
- Two of the four legacy charts were **empty**: their axes are fixed (level 8–16 m and 8–20 m)
  from an earlier project, and this project's levels are −4 to +2 m.
- Legacy titles mix Danish and English ("Vandindhold", "Vingeforsøg" on the level charts).
- The flint rule in the legacy macro edits GEOL_GEOL (column 5), not the legend code GEOL_LEG.
- The legacy macro labels LOCA_LOCX as "North" and LOCA_LOCY as "East"; the new points table
  uses the AGS meaning (LOCX = east).
