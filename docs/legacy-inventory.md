# Legacy tool inventory: gINT_Plotting_Tool_v3.11.xlsm

What the Excel/VBA tool plots and tabulates, so the new tool can reproduce all of it.
Extracted on 2026-12-04 from workbook structure and VBA only. No cell values were read.

## How the legacy tool works

1. **Import** (`modImportData.proGetData`): opens a gINT-exported .xlsx (one sheet per AGS
   group) and builds one Excel table per data sheet. For every row it adds derived columns:

   | Column | How it is derived |
   |---|---|
   | `Depth` | the group's depth column renamed (see below) |
   | `Elevation` | `LOCA` ground level of the point |
   | `Level` | `Elevation - Depth` (m DVR90) |
   | `GEOL_LEG_C` | legend code of the `GEOL` layer containing the depth (top <= d < base; d = base also matches); `NA` if none |
   | `WETH_WETH_C` | `"H" & WETH_WETH` of the `WETH` layer containing the depth; `NA` if none |
   | `WETH_GEOL` | `WETH_WETH_C & " - " & GEOL_LEG_C` |
   | `LVL_CAT` | level band from `Settings.tblLvlCat` (only RUCS and IVAN), e.g. `"10 to 05"` |
   | `Level_ID`, `Depth_ID` | Level/Depth rounded down (VBA `Int`: −6.3 → −7; seen in the legacy tool's tables) |
   | `LEGEND` | per-sheet formula from `Settings.tblSoilType` |

   Depth column per group: `SAMP, ISPT, CORE, WETH, GEOL` → `<GROUP>_TOP`;
   `WSTG, SCPT, IVAN, IDEN` → `<GROUP>_DPTH`; lab groups (`LNMC, LLPL, GRAG, GRAT, RUCS, RWCO,
   RDEN, RTEN, GCHM`) → `SPEC_DPTH`; `FRAC` → `FRAC_FROM`.

   Special cases (`proSpecificAdjustments`, `fncCorrectWETH`, `fncFindFlint`):
   - `WETH`, `WETH_CL`, `FRAC`: `Layer_Thickness = base - top`.
   - `WETH_CL`: gaps between weathering intervals are inserted as core loss (`H0`), and all
     intervals are split into 0.05 m slices.
   - `RUCS_YNG`: rows duplicated with `TYPE` = "End plates" / "Strain gauges";
     `RUCS_E50` and `RUCS_STR` take the `LRE50/LSTR` (end plates) or `SRE50/SSTR` (strain gauges) value.
   - `RUCS_DEN`, `RDEN_DEN`: rows duplicated with `TYPE` = "Bulk" / "Dry"; `DUW_BUW` takes `*_BUW` or `*_DUW`.
   - `GEOL`: descriptions matching the flint description (`Settings.tblFlintDescription`) get the
     next non-flint description of the same point appended in brackets.
   - `GRAT`: the `Reading` column is a placeholder (always 1); marked TODO in the VBA. **The PSD
     chart therefore never worked correctly in v3.11.**

2. **Power Query + Data Model** refresh the pivot tables (statistics). Not inspected (not approved).

3. **Filter** (`ReactToSlicers`): slicers filter every data table. Then each chart is rebuilt
   (`modCategorize.proCategorize`):
   - The chart's AltText holds `#<data sheet>#<y column>#<x column>#<category>`.
   - The table is sorted by the category column and one series is added per category value.
   - Category is one of `GEOL_LEG_C`, `WETH_WETH_C`, `WETH_GEOL`, `LEGEND`.
   - Marker fill/border colour, symbol and size per category come from `Settings` tables
     (`tblGEOL_LEG_C`, `tblWETH_GEOL`, `tblLEGEND`); line colour/style/width for PSD from `tblPSD`.
     Fallback: black square.
   - Optional grey "Background" point cloud of all data (unfiltered) behind the series
     (`tblShowPoint_*`, colour from `tblPointCloud`).
   - Series order follows `tblGEOL_LEG_C` "Plot order".
   - Size: 13.5 × 13.5 cm, PLA 20 × 13.5 cm, PSD 27 × 13.5 cm.
   - Rebuilding every chart one series at a time through COM is what makes the legacy tool slow.

## Figures (37 distinct charts)

Axis conventions: "vs Level" = Level (m DVR90) on the y axis; "vs Depth" = Depth (m b.g.) on a
reversed y axis. Unless stated otherwise the x axis is on top, the chart is a scatter plot with
square markers, and points are coloured by category.

### Dashboard_Soil

| # | Chart | Data | x | y | Notes |
|---|---|---|---|---|---|
| S1 | Particle size distribution | GRAT | sieve size [mm], log, 0.001–60 | % passing, 0–100 | one line per sample; grading envelope bands as background area; legend de-duplicated |
| S2 | SPT vs level | ISPT | `ISPT_NVAL` | Level | x title "Standard Penetration Test, SPT N [-]" |
| S3 | SPT vs depth | ISPT | `ISPT_NVAL` | Depth | |
| S4 | Vane test vs level | IVAN | `IVAN_IVAN` [kPa] | Level | Danish titles ("Vingeforsøg") |
| S5 | Vane test vs depth | IVAN | `IVAN_IVAN` [kPa] | Depth | |
| S6 | Plasticity chart | LLPL | `LLPL_LL` [%], 0–100 | `LLPL_PI` [%], 0–60 | A-line and U-line (named series in Graphs sheet), x axis at bottom |
| S7 | Moisture content vs level | LNMC | `LNMC_MC` [%], max 40 | Level | Danish titles |
| S8 | Moisture content vs depth | LNMC | `LNMC_MC` [%], max 50 | Depth | |

### Dashboard_Rock

| # | Chart | Data | x | y | Notes |
|---|---|---|---|---|---|
| R1 | UCS vs level | RUCS_WETH | `RUCS_UCS` [MPa] | Level | |
| R2 | UCS vs depth | RUCS_WETH | `RUCS_UCS` | Depth | |
| R3 | UCS vs bulk density | RUCS_WETH | `RUCS_BDEN` [Mg/m³] | `RUCS_UCS`, log | x at bottom |
| R4 | UCS vs moisture content | RUCS_WETH | `RUCS_MC` [%] | `RUCS_UCS`, log | x at bottom |
| R5 | Rock moisture (RUCS) vs level | RUCS_GEO | `RUCS_MC` | Level | |
| R6 | Rock moisture (RUCS) vs depth | RUCS_GEO | `RUCS_MC` | Depth | |
| R7 | Rock moisture (RWCO) vs level | RWCO | `RWCO_MC` | Level | inferred (#REF! in workbook) |
| R8 | Rock moisture (RWCO) vs depth | RWCO | `RWCO_MC` | Depth | inferred |
| R9 | Rock density (RDEN) vs level | RDEN_DEN | `DUW_BUW` [kN/m³] | Level | bulk + dry |
| R10 | Rock density (RDEN) vs depth | RDEN_DEN | `DUW_BUW` | Depth | |
| R11 | Rock density, geophysical vs level | IDEN | `IDEN_BUW` | Level | |
| R12 | Rock density, geophysical vs depth | IDEN | `IDEN_BUW` | Depth | |
| R13 | Rock density (RUCS) vs level | RUCS_DEN | `DUW_BUW` | Level | bulk + dry |
| R14 | Rock density (RUCS) vs depth | RUCS_DEN | `DUW_BUW` | Depth | |
| R15 | Brazilian tensile strength vs level | RTEN | `RTEN_TENS` [MPa] | Level | inferred |
| R16 | Brazilian tensile strength vs depth | RTEN | `RTEN_TENS` | Depth | inferred |
| R17 | Brazilian vs moisture content | RTEN | `RTEN_MC` | `RTEN_TENS`, log | inferred |
| R18 | Brazilian vs bulk density | RTEN | `Bulk_Density` | `RTEN_TENS`, log | inferred |
| R19 | E50 vs axial strain (end plates) | RUCS_WETH | `RUCS_LSTR` [%], log | `RUCS_LRE50` [MPa] | |
| R20 | E50 vs axial strain (strain gauges) | RUCS_WETH | `RUCS_SSTR`, log | `RUCS_SRE50` | |
| R21 | E50 vs axial strain (both) | RUCS_YNG | `RUCS_STR`, log | `RUCS_E50` | |
| R22 | E50 (end plates) vs level | RUCS_WETH | `RUCS_LRE50` | Level | |
| R23 | E50 (strain gauges) vs level | RUCS_WETH | `RUCS_SRE50` | Level | |
| R24 | E50 (both) vs level | RUCS_YNG | `RUCS_E50` | Level | |
| R25 | E50 (end plates) vs depth | RUCS_WETH | `RUCS_LRE50` | Depth | |
| R26 | E50 (strain gauges) vs depth | RUCS_WETH | `RUCS_SRE50` | Depth | |
| R27 | E50 (both) vs depth | RUCS_YNG | `RUCS_E50` | Depth | |
| R28 | RQD vs level | CORE | `CORE_RQD` [%] | Level | inferred |
| R29 | RQD vs depth | CORE | `CORE_RQD` | Depth | inferred |

### Tables_Rock (bar charts)

| # | Chart | Data | Notes |
|---|---|---|---|
| T1 | Induration (weathering) distribution, all | WETH | % of logged thickness per class H1–H5 (column chart) |
| T2 | Induration distribution incl. core loss | WETH_CL | H0–H5 |
| T3 | Same per geology unit | WETH | |
| T4 | Same per geology unit incl. core loss | WETH_CL | |
| T5 | Induration distribution vs level | WETH | 100% stacked horizontal bars per level band |
| T6 | Induration distribution vs level incl. core loss | WETH_CL | |

(Fracture index FI1–FI5 distribution is tabulated in PivotTable13/16 but not charted.)

## Tables (summary statistics; Excel Data Model pivots)

Each "statistics" table has, per group: count, min, max, average, standard deviation,
"Range, Min", "Conservative Mean", "Range, Max" (the last three use the percentiles in
`Settings.tblRangeMinMax`; exact DAX formulas not inspected).

| Sheet | Parameter | Grouped by |
|---|---|---|
| Soil | `LNMC_MC` | geology (Index, GEOL_LEG_C) |
| Soil | `IVAN_IVAN` | geology; and level band × geology |
| Soil | `LLPL_PI` | geology |
| Soil | `ISPT_NVAL` | geology |
| Soil | GRAG fractions (gravel/sand/silt/clay…) | fraction × geology; compact: geology × fraction (average) |
| Soil | point table: East, North, Elevation, hole depth, top/base/thickness of selected geology | PointID |
| Rock | `RWCO_MC`, `RUCS_MC`, `IDEN_BUW`, `CORE_RQD` | geology |
| Rock | `RDEN` bulk/dry unit weight | geology × TYPE |
| Rock | `RUCS_UCS` | geology × weathering; geology × level band |
| Rock | `RTEN_TENS` | geology × weathering |
| Rock | `RUCS_E50` | geology × weathering (filter: end plates / strain gauges) |
| Rock | averages of TENS, UCS, E50 (end plates), E50 (strain gauges) | geology |
| Rock | weathering class thickness % (H1–H5, H0–H5) | all; per geology |
| Rock | fracture index class % (FI1–FI5) | all; per geology |

## Filters (slicers) the user can apply

Geology (`GEOL_LEG_C` and main group), weathering, point/point group, level category. Soil
tables ignore weathering filters.

## Status in the new tool (2026-12-04)

- All 43 charts are in `src/plottool/figures/catalog.py`. Columns and colour-by categories
  are taken from the charts' AltText, which was read with approval.
- Category colours and symbols, the level bands, the percentiles (5/40/95) and the flint
  description were converted from the Settings sheet into `src/plottool/config/styles.json`.
- The 21 statistics and distribution tables are in `src/plottool/tables/stats.py`.

## Open questions

1. Real gINT SQL schema: table/column names for the groups above (only `data/queries.py` changes).
2. ~~Exact definitions of "Range, Min", "Conservative Mean", "Range, Max".~~ Answered 2026-12-07
   from the DAX measures: ROUND(PERCENTILE.INC(x; 5 / 40 / 95 %); decimals per measure). The
   averages table is thickness-weighted; see docs/legacy-comparison.md.
3. PSD: the legacy `Reading` placeholder is not needed; the new tool plots `GRAT_PERP` against `GRAT_SIZE`.
   The grading envelope bands in the legacy Graphs sheet (F36:F39) are replaced by the ISO 14688 fraction band.
4. The legacy Tables_Rock bar charts referenced single pivot rows; the new tool shows overall and
   per-geology distributions. Check that this matches how they were used in reports.
