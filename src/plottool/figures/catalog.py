"""Every figure the tool can make, as data. Taken from the legacy charts' AltText
(#sheet #y #x #category); axes, titles and decorations come from the legacy charts themselves
(config/chart_formats.json, figures/excel.py). See docs/legacy/inventory.md.

To add a figure: add a FigureSpec to FIGURES, naming a legacy chart in config/chart_formats.json
(tests/test_calc_and_figures.py checks that it is there). To add a kind of figure: write its draw function
(figures/scatter.py, figures/special.py) and add a FigureType to TYPES.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from . import scatter, special


@dataclass(frozen=True)
class FigureType:
    """What every figure of one kind shares."""

    draw: Callable  # module-level function (figure jobs are sent to worker processes)
    columns: Callable[[dict], list[str]]  # dataset columns the figure needs, from its params
    from_sheet: bool  # the legacy chart is drawn from a data sheet, not a pivot chart (datasets.legacy_chart_rows)
    background: bool = False  # can show all data as a grey point cloud (legacy "Show background data")
    ranges: bool = False  # can show one grey band per geology code instead of the curves (special.grain_size)
    adjustable_axes: bool = False  # the user can set its axis limits and log scale (excel.with_axes)


def _xy_columns(p: dict) -> list[str]:
    return list(dict.fromkeys([p["x"], p["y"], p["category"]]))


def _class_columns(p: dict) -> list[str]:
    return ["GEOL_LEG_C", "Level", "Layer_Thickness", p["cls"]]


TYPES = {
    "scatter": FigureType(
        scatter.category_scatter, _xy_columns, from_sheet=True, background=True, adjustable_axes=True
    ),
    "plasticity": FigureType(scatter.category_scatter, _xy_columns, from_sheet=True, adjustable_axes=True),
    "grain_size": FigureType(
        special.grain_size,
        lambda _p: ["LEGEND", "GEOL_LEG_C", "GRAT_SIZE", "GRAT_PERP"],
        from_sheet=True,
        adjustable_axes=True,
        ranges=True,
    ),
    "class_distribution": FigureType(special.class_distribution, _class_columns, from_sheet=False),
    "class_vs_level": FigureType(special.class_vs_level, _class_columns, from_sheet=False),
    "class_scatter": FigureType(
        scatter.class_scatter, _xy_columns, from_sheet=True, background=True, adjustable_axes=True
    ),
}


@dataclass(frozen=True)
class FigureSpec:
    id: str
    section: str  # "Soil", "Rock" or "Weathering" (UI grouping)
    title: str
    dataset: str  # key of calc.datasets.DATASETS
    legacy: str  # chart name in the Excel tool: its axes, titles and decorations (config/chart_formats.json)
    kind: str = "scatter"  # key of TYPES
    params: dict = field(default_factory=dict)

    @property
    def type(self) -> FigureType:
        return TYPES[self.kind]


def _vs(id_, section, title, dataset, x, category, legacy):
    """The legacy pattern: the same parameter plotted against Level and against Depth."""
    return [
        FigureSpec(
            f"{id_}_{axis.lower()}",
            section,
            f"{title} vs {axis.lower()}",
            dataset,
            params=dict(x=x, y=axis, category=category),
            legacy=legacy.format(axis),
        )
        for axis in ("Level", "Depth")
    ]


def _xy(id_, section, title, dataset, x, y, category, legacy):
    return FigureSpec(id_, section, title, dataset, params=dict(x=x, y=y, category=category), legacy=legacy)


FIGURES: list[FigureSpec] = [
    # ---- Soil (Dashboard_Soil)
    FigureSpec("psd", "Soil", "Particle size distribution", "GRAT", kind="grain_size", legacy="PSD_Chart"),
    *_vs("spt", "Soil", "Standard Penetration Test", "ISPT", "ISPT_NVAL", "GEOL_LEG_C", "Chart_StdPen{}"),
    *_vs("vane", "Soil", "Vane test", "IVAN", "IVAN_IVAN", "GEOL_LEG_C", "Chart_VaneTest{}"),
    FigureSpec(
        "plasticity",
        "Soil",
        "Plasticity chart",
        "LLPL",
        kind="plasticity",
        params=dict(x="LLPL_LL", y="LLPL_PI", category="GEOL_LEG_C"),
        legacy="PLA_Chart1",
    ),
    *_vs("soil_mc", "Soil", "Moisture content of soil", "LNMC", "LNMC_MC", "GEOL_LEG_C", "Chart_MoistContSoil{}"),
    # ---- Rock (Dashboard_Rock)
    *_vs("ucs", "Rock", "UCS", "RUCS_WETH", "RUCS_UCS", "WETH_GEOL", "Chart_USCvs{}"),
    _xy(
        "ucs_bden",
        "Rock",
        "UCS vs bulk density",
        "RUCS_WETH",
        "RUCS_BDEN",
        "RUCS_UCS",
        "WETH_GEOL",
        "Chart_USCvsBulkDen",
    ),
    _xy(
        "ucs_mc",
        "Rock",
        "UCS vs moisture content",
        "RUCS_WETH",
        "RUCS_MC",
        "RUCS_UCS",
        "WETH_GEOL",
        "Chart_USCvsMoisCont",
    ),
    *_vs(
        "rucs_mc",
        "Rock",
        "Moisture content of rock (RUCS)",
        "RUCS_GEO",
        "RUCS_MC",
        "GEOL_LEG_C",
        "Chart_RUCS_MoistRock{}",
    ),
    *_vs(
        "rwco_mc", "Rock", "Moisture content of rock (RWCO)", "RWCO", "RWCO_MC", "GEOL_LEG_C", "Chart_RWCO_MoistRock{}"
    ),
    *_vs("rden", "Rock", "Density of rock (RDEN)", "RDEN_DEN", "DUW_BUW", "LEGEND", "Chart_RDEN_DensRock{}"),
    _xy(
        "rden_bden_level",
        "Rock",
        "Bulk density of rock vs level",
        "RDEN",
        "RDEN_BDEN",
        "Level",
        "GEOL_LEG_C",
        "Chart_RDEN_BulkDensLevel",
    ),
    *_vs("iden", "Rock", "Density of rock – geophysical", "IDEN", "IDEN_BUW", "GEOL_LEG_C", "Chart_IDEN_DensRock{}"),
    *_vs("rucs_den", "Rock", "Density of rock (RUCS)", "RUCS_DEN", "DUW_BUW", "LEGEND", "Chart_RUCS_DensRock{}"),
    *_vs("bts", "Rock", "Brazilian tensile strength", "RTEN", "RTEN_TENS", "WETH_GEOL", "Chart_BrazileVs{}"),
    _xy(
        "bts_mc",
        "Rock",
        "Brazilian tensile strength vs moisture content",
        "RTEN",
        "RTEN_MC",
        "RTEN_TENS",
        "WETH_GEOL",
        "Chart_BrazileVsMoisCont",
    ),
    _xy(
        "bts_bden",
        "Rock",
        "Brazilian tensile strength vs bulk density",
        "RTEN",
        "Bulk_Density",
        "RTEN_TENS",
        "WETH_GEOL",
        "Chart_BrazileVsBulkDens",
    ),
    _xy(
        "e50_strain_ep",
        "Rock",
        "Youngs modulus vs axial strain (end plates)",
        "RUCS_WETH",
        "RUCS_LSTR",
        "RUCS_LRE50",
        "WETH_GEOL",
        "Chart_YngVsAxial_EndPlates",
    ),
    _xy(
        "e50_strain_sg",
        "Rock",
        "Youngs modulus vs axial strain (strain gauges)",
        "RUCS_WETH",
        "RUCS_SSTR",
        "RUCS_SRE50",
        "WETH_GEOL",
        "Chart_YngVsAxial_Strain",
    ),
    _xy(
        "e50_strain_both",
        "Rock",
        "Youngs modulus vs axial strain (end plates / strain gauges)",
        "RUCS_YNG",
        "RUCS_STR",
        "RUCS_E50",
        "LEGEND",
        "Chart_YngVsAxial_EndPlatesStrain",
    ),
    *_vs(
        "e50_ep",
        "Rock",
        "Youngs modulus (end plates)",
        "RUCS_WETH",
        "RUCS_LRE50",
        "WETH_GEOL",
        "Chart_YngVsAxial_EndPlates{}",
    ),
    *_vs(
        "e50_sg",
        "Rock",
        "Youngs modulus (strain gauges)",
        "RUCS_WETH",
        "RUCS_SRE50",
        "WETH_GEOL",
        "Chart_YngVsAxial_Strains{}",
    ),
    *_vs(
        "e50_both",
        "Rock",
        "Youngs modulus (end plates / strain gauges)",
        "RUCS_YNG",
        "RUCS_E50",
        "LEGEND",
        "Chart_YngVsAxial_EP_Strain{}",
    ),
    *_vs("rqd", "Rock", "RQD", "CORE", "CORE_RQD", "GEOL_LEG_C", "Chart_RQDvs{}"),
    # ---- Weathering (Tables_Rock bar charts)
    FigureSpec(
        "weth_dist",
        "Weathering",
        "Induration distribution",
        "WETH",
        kind="class_distribution",
        params=dict(cls="WETH_WETH_C", classes=["H1", "H2", "H3", "H4", "H5"]),
        legacy="Chart 6",
    ),
    FigureSpec(
        "weth_dist_cl",
        "Weathering",
        "Induration distribution incl. core loss",
        "WETH_CL",
        kind="class_distribution",
        params=dict(cls="WETH_WETH_C", classes=["H0", "H1", "H2", "H3", "H4", "H5"]),
        legacy="Chart 16",
    ),
    FigureSpec(
        "weth_dist_geol",
        "Weathering",
        "Induration distribution per geology unit",
        "WETH",
        kind="class_distribution",
        params=dict(cls="WETH_WETH_C", classes=["H1", "H2", "H3", "H4", "H5"], by_geology=True),
        legacy="Chart 5",
    ),
    FigureSpec(
        "weth_dist_geol_cl",
        "Weathering",
        "Induration distribution per geology unit incl. core loss",
        "WETH_CL",
        kind="class_distribution",
        params=dict(cls="WETH_WETH_C", classes=["H0", "H1", "H2", "H3", "H4", "H5"], by_geology=True),
        legacy="Chart 15",
    ),
    FigureSpec(
        "weth_level",
        "Weathering",
        "Induration distribution vs level",
        "WETH",
        kind="class_vs_level",
        params=dict(cls="WETH_WETH_C", classes=["H1", "H2", "H3", "H4", "H5"]),
        legacy="Chart 14",
    ),
    FigureSpec(
        "weth_level_cl",
        "Weathering",
        "Induration distribution vs level incl. core loss",
        "WETH_CL",
        kind="class_vs_level",
        params=dict(cls="WETH_WETH_C", classes=["H0", "H1", "H2", "H3", "H4", "H5"]),
        legacy="Chart 17",
    ),
    # one point per logged interval, at its mid level, not weighted by thickness (the tool's own)
    FigureSpec(
        "weth_points_level",
        "Weathering",
        "Induration vs level",
        "WETH",
        kind="class_scatter",
        params=dict(x="WETH_WETH_C", y="Level_Mid", category="GEOL_LEG_C", classes=["H1", "H2", "H3", "H4", "H5"]),
        legacy="Chart_WETH_InduLevel",
    ),
    FigureSpec(
        "weth_points_level_cl",
        "Weathering",
        "Induration vs level incl. core loss",
        "WETH_CL_WHOLE",
        kind="class_scatter",
        params=dict(
            x="WETH_WETH_C", y="Level_Mid", category="GEOL_LEG_C", classes=["H0", "H1", "H2", "H3", "H4", "H5"]
        ),
        legacy="Chart_WETH_InduLevel",
    ),
]

BY_ID = {f.id: f for f in FIGURES}
SECTIONS = ["Soil", "Rock", "Weathering"]
