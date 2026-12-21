# Legacy rules the program follows

What the new tool copies from the legacy Excel tool (`gINT_Plotting_Tool_v3.11.xlsm`), and where it
differs on purpose. This file is kept current: when a rule changes, change it here. The dated
record of how each rule was found and checked is in [history.md](history.md); what the legacy
tool contains is in [inventory.md](inventory.md). The legacy bugs are numbered as
`tools/legacy/legacy_compare.py` reports them ("legacy bug N").

## Import (`calc/datasets.py`)

- **Depth** is the group's own depth column: `SPEC_DPTH` for the lab groups (LNMC, LLPL, GRAG,
  GRAT, RUCS, RWCO, RDEN, RTEN), `ISPT_TOP`, `IVAN_DPTH`, `IDEN_DPTH`, `CORE_TOP`, `FRAC_FROM`,
  `WETH_TOP`.
- **Level** = ground level of the point (`LOCA_LOCZ`) − depth. `Level_ID` / `Depth_ID` are rounded
  down (VBA `Int`: −6.3 → −7).
- **Geology at depth**: the `GEOL_LEG` code of the layer of the same point with top ≤ depth < base;
  a depth on a boundary takes the deeper layer, and the base of the last layer still counts. No
  layer: `NA`. **Weathering at depth** likewise from WETH, as `H<class>`. `WETH_GEOL` is
  "weathering - geology".
- **Level bands** (IVAN, RUCS; limits from the Settings sheet): hi ≥ level > lo, labelled "6 to 4";
  outside the limits "> 6" / "< −6" (legacy bug 2).
- **Stacked datasets**: RUCS_YNG has each RUCS row twice, "End plates" (`RUCS_LRE50`, `RUCS_LSTR`)
  and "Strain gauges" (`RUCS_SRE50`, `RUCS_SSTR`); RUCS_DEN and RDEN_DEN twice, "Bulk" and "Dry".
- **Weathering**: WETH keeps whole intervals, each counted under the geology at its top (the
  per-unit distribution and the averages weights). WETH_CL adds the gaps between intervals as core
  loss (class 0) and splits everything into 5 cm slices (the slice count rounded first, as the
  legacy loop does). `Layer_Thickness` = base − depth (WETH, WETH_CL, FRAC).
- **LEGEND**: GRAG / GRAT "geology#sample", IDEN "point - geology", RUCS_YNG "weathering - geology -
  type", RUCS_DEN / RDEN_DEN "geology - type".
- **Flint**: a flint layer's `GEOL_GEOL` gets the next non-flint value below appended, "FLINT (BZ)".
  No figure or table uses `GEOL_GEOL`, so this has no visible effect (as in the legacy tool).

## Filters

- **Slicers**: the soil datasets ignore the weathering filter; WETH and WETH_CL ignore both the
  geology and the weathering filter. A filter with everything ticked is no filter.
- **"Apply filter" hides NA in the charts drawn from data sheets** (scatter, plasticity, grain size;
  `datasets.legacy_chart_rows`): rows with geology NA (soil and rock data) and weathering NA (rock
  data) are left out, because the legacy macro filters every sheet to the slicer items, which never
  include NA. The weathering bar charts and all tables keep NA (legacy pivots: "(blank)").

## Figures (`figures/`)

- **Content from the legacy chart** (`config/chart_formats.json`): axis titles, chart titles, log
  scales, reversed axes, which side an axis sits on, number formats, bar colours, decorations
  (plasticity zones and lines, the grain size fraction table, legacy bug 10 included).
- **Fixed axis limits only on the grain size and plasticity charts** (`excel.FIXED_LIMITS`), also
  where they hide points. Points outside are hidden, a marker on the limit is drawn whole. Where
  only one limit is fixed, the other is chosen from the points inside it. All other figures scale
  to their data (matplotlib's limits and ticks).
- **Series**: one per category value, alphabetical (case-insensitive). The legend has only the
  categories with a point (or curve) drawn.
- **Styles** from `config/styles.json` (the Settings sheet): marker, size, fill and edge colour per
  category; line colour, dash and width per geology code on the grain size chart. A grain size
  curve without a style row: grey RGB(180,180,180), solid, 1 pt. A category without one is not
  copied: the legacy tool draws them all as the same black square (size 15, 10 for other kinds of
  category); the new tool gives them matplotlib's default colours (tab10, in series order) as
  circles of size 6, so they can be told apart (decided 2026-12-21; e.g. "H3 - K", where the
  Settings sheet only has the limestone subtypes). Marker sizes are converted so they draw as
  large as Excel's.
- The look (fonts, gridlines, legend place, figure sizes) is the tool's own.
- Chart 5 / 15 (distribution per geology unit): one figure per unit.

## Tables (`tables/stats.py`)

- **Statistics**: count, min, max, mean, sample standard deviation, and the 5th / 40th / 95th
  percentiles (Excel `PERCENTILE.INC`; legacy "Range, Min" / "Conservative Mean" / "Range, Max").
- **Rounding**: mean, st. dev and percentiles are rounded like Excel `ROUND` (halves away from
  zero, on the number as Excel shows it, 15 significant digits); min and max are not. Decimals per
  measure: % 1, kPa 0, MPa 1, kN/m³ 1, SPT N 1, RQD 0, E50 0.
- **Row order**: tables with one row per geology unit order the units by their average top depth
  in GEOL (legacy `dimGEOL`); all others are alphabetical with NA last. Level bands go from high to
  low; the GRAG table is per fraction, then unit.
- **Averages per unit**: each weathering class weighted by its logged thickness in the unit
  (w_c); strength = ROUND(Σ ROUND(mean_c, 1) · w_c, 1) (tensile strength, UCS), E50 =
  ROUND(1 / Σ (w_c / mean_c), 0). Only classes with both tests and thickness count; a unit where
  none has both is left out.
- **Distributions** (weathering, fracture index): % of logged thickness per class, one row for
  all and one per geology unit; a unit with no logged thickness is left out; an empty log gives
  an empty table.
- **GRAG compact**: "mean\n (min-max), (st. dev)" in whole %, "-" for the st. dev of one test.
- **Points table**: `LOCA_LOCX` is east, `LOCA_LOCY` north (the AGS meaning; the legacy macro had
  them the other way round). The legacy Level top / base columns are not in the new tool.

## Legacy bugs (not copied, unless stated)

1. **Series ranges** (`modCategorize.proCategorize`): when the alphabetically last category has
   one row, its series also takes the row above (another category's point); when the last
   category reaches the end of the table, its last row is dropped.
2. **Level bands outside the Settings limits**: IVAN levels above 6 *and* below −6 are both
   labelled "-6 to NA"; RUCS levels above −3 " to NA". The new tool says "> 6", "< −6", "> −3",
   writes in-range bands without zero padding ("6 to 4", legacy "06 to 04"), and orders bands by
   level (the legacy pivots sort the labels as text, ignoring the minus sign).
3. **IDEN statistics**: the legacy pivot shows the 95th percentile as "Range, Min" and the 5th as
   "Range, Max".
4. **WETH_CL import** (`fncCorrectWETH`) uses column positions from the old gINT database; with an
   AGS export it stops with a run-time error, so the "incl. core loss" outputs are empty.
5. **The import reads sheets named after the datasets** (`RUCS_WETH`, `RUCS_GEO`, `RUCS_YNG`,
   `RUCS_DEN`, `RDEN_DEN`, `WETH_CL`), which an AGS export doesn't have: with a real export those
   charts and tables are empty. (`tools/legacy/legacy_export.py` adds copies of those sheets.)
6. **Power Queries need columns an AGS export lacks**: the RUCS queries type `SAMP_Depth` /
   `GintRecID` (old gINT names), so with a real export every RUCS table is empty; GRAG, FRAC and
   IDEN need `GRAG_VCRE`, `FRAC_REM`, `IDEN_IDEN`. (`legacy_export.py` adds them.)
7. **"Apply filter"** (`ReactToSlicers`) stops with a run-time error on the synthetic data, so the
   automated legacy runs rebuild the charts without it; the comparison then keeps the NA rows.
8. **Phantom row**: `fncGetgINTData` sizes its array one row too large, so every imported table
   ends in an empty row, which becomes weathering "H", geology "NA": a legend entry "H - NA" (or
   "NA") without points on many charts.
9. **Chart 5 / 6 drop H1**: the chart's data range starts one column into the pivot table.
10. **Grain size fraction table** (copied as is): its limits are 0.5 / 1.5 / 6 / 60 mm, where
    DS/EN ISO 14688-1 has 0.63 / 2 / 6.3 / 63 mm.

## Other differences

- **Reading the GEOL sheet**: the legacy import takes top, base and code from columns 2, 3 and 5
  by position and treats an empty depth as 0; the new tool reads the columns by name and leaves a
  sample without depth out of the geology lookup (NA). On a real export both gave the same NA
  rows (`tools/legacy/na_diagnose.py` checks an export without showing its values).
- Legacy titles mix Danish and English ("Vandindhold", "Vingeforsøg" on the level charts only); the
  new tool draws every figure in English or Danish, switched with EN | DA in the top bar (`figures/language.py`).
