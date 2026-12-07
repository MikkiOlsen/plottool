"""Every figure the tool can make, as data. Taken from the legacy charts' AltText
(#sheet #y #x #category) and axis settings; see docs/legacy-inventory.md.

To add a figure: add a FigureSpec here. Nothing else needs to change.
"""

from dataclasses import dataclass, field

from .scatter import DEPTH_LABEL, LEVEL_LABEL


@dataclass(frozen=True)
class FigureSpec:
    id: str
    section: str          # "Soil", "Rock" or "Weathering" (UI grouping)
    title: str
    dataset: str          # key of calc.datasets.DATASETS
    kind: str = "scatter"  # scatter | plasticity | grain_size | class_distribution | class_vs_level
    params: dict = field(default_factory=dict)
    legacy: str = ""      # chart name in the Excel tool


def _vs(id_, section, title, dataset, x, xlabel, category, legacy, **extra):
    """The legacy pattern: the same parameter plotted against Level and against Depth."""
    return [
        FigureSpec(f"{id_}_level", section, f"{title} vs level", dataset, params=dict(
            x=x, y="Level", category=category, xlabel=xlabel, ylabel=LEVEL_LABEL, **extra),
            legacy=legacy.format("Level")),
        FigureSpec(f"{id_}_depth", section, f"{title} vs depth", dataset, params=dict(
            x=x, y="Depth", category=category, xlabel=xlabel, ylabel=DEPTH_LABEL, **extra),
            legacy=legacy.format("Depth")),
    ]


def _xy(id_, section, title, dataset, x, y, xlabel, ylabel, category, legacy, **extra):
    return FigureSpec(id_, section, title, dataset, params=dict(
        x=x, y=y, category=category, xlabel=xlabel, ylabel=ylabel, **extra), legacy=legacy)


UCS = "Unconfined Compressive Strength (MPa)"
E50 = "Youngs modulus E50 (MPa)"
STRAIN = "Axial strain (%)"
DENSITY = "Density (kN/m3)"
BTS = "Brazilian tensile strength (MPa)"

FIGURES: list[FigureSpec] = [
    # ---- Soil (Dashboard_Soil)
    FigureSpec("psd", "Soil", "Particle size distribution", "GRAT", kind="grain_size", legacy="PSD_Chart"),
    *_vs("spt", "Soil", "Standard Penetration Test", "ISPT", "ISPT_NVAL",
         "Standard Penetration Test, SPT N [-]", "GEOL_LEG_C", "Chart_StdPen{}"),
    *_vs("vane", "Soil", "Vane test", "IVAN", "IVAN_IVAN",
         "Undisturbed Vane Shear Strength (kPa)", "GEOL_LEG_C", "Chart_VaneTest{}"),
    FigureSpec("plasticity", "Soil", "Plasticity chart", "LLPL", kind="plasticity", params=dict(
        x="LLPL_LL", y="LLPL_PI", category="GEOL_LEG_C", xlabel="Liquid Limit [%]",
        ylabel="Plasticity Index [%]", xlim=(0, 100), ylim=(0, 60), plasticity_lines=True),
        legacy="PLA_Chart1"),
    *_vs("soil_mc", "Soil", "Moisture content of soil", "LNMC", "LNMC_MC",
         "Moisture content (%)", "GEOL_LEG_C", "Chart_MoistContSoil{}"),

    # ---- Rock (Dashboard_Rock)
    *_vs("ucs", "Rock", "UCS", "RUCS_WETH", "RUCS_UCS", "UCS (MPa)", "WETH_GEOL", "Chart_USCvs{}"),
    _xy("ucs_bden", "Rock", "UCS vs bulk density", "RUCS_WETH", "RUCS_BDEN", "RUCS_UCS",
        "Bulk Density (Mg/m3)", UCS, "WETH_GEOL", "Chart_USCvsBulkDen", ylog=True),
    _xy("ucs_mc", "Rock", "UCS vs moisture content", "RUCS_WETH", "RUCS_MC", "RUCS_UCS",
        "Moisture content (%)", UCS, "WETH_GEOL", "Chart_USCvsMoisCont", ylog=True),
    *_vs("rucs_mc", "Rock", "Moisture content of rock (RUCS)", "RUCS_GEO", "RUCS_MC",
         "Moisture content (%)", "GEOL_LEG_C", "Chart_RUCS_MoistRock{}"),
    *_vs("rwco_mc", "Rock", "Moisture content of rock (RWCO)", "RWCO", "RWCO_MC",
         "Moisture content (%)", "GEOL_LEG_C", "Chart_RWCO_MoistRock{}"),
    *_vs("rden", "Rock", "Density of rock (RDEN)", "RDEN_DEN", "DUW_BUW", DENSITY, "LEGEND",
         "Chart_RDEN_DensRock{}"),
    *_vs("iden", "Rock", "Density of rock – geophysical", "IDEN", "IDEN_BUW", DENSITY, "GEOL_LEG_C",
         "Chart_IDEN_DensRock{}"),
    *_vs("rucs_den", "Rock", "Density of rock (RUCS)", "RUCS_DEN", "DUW_BUW", DENSITY, "LEGEND",
         "Chart_RUCS_DensRock{}"),
    *_vs("bts", "Rock", "Brazilian tensile strength", "RTEN", "RTEN_TENS", BTS, "WETH_GEOL",
         "Chart_BrazileVs{}"),
    _xy("bts_mc", "Rock", "Brazilian tensile strength vs moisture content", "RTEN", "RTEN_MC", "RTEN_TENS",
        "Moisture content (%)", BTS, "WETH_GEOL", "Chart_BrazileVsMoisCont", ylog=True),
    _xy("bts_bden", "Rock", "Brazilian tensile strength vs bulk density", "RTEN", "Bulk_Density", "RTEN_TENS",
        "Bulk density (kN/m3)", BTS, "WETH_GEOL", "Chart_BrazileVsBulkDens", ylog=True),
    _xy("e50_strain_ep", "Rock", "Youngs modulus vs axial strain (end plates)", "RUCS_WETH", "RUCS_LSTR",
        "RUCS_LRE50", STRAIN, E50, "WETH_GEOL", "Chart_YngVsAxial_EndPlates", xlog=True),
    _xy("e50_strain_sg", "Rock", "Youngs modulus vs axial strain (strain gauges)", "RUCS_WETH", "RUCS_SSTR",
        "RUCS_SRE50", STRAIN, E50, "WETH_GEOL", "Chart_YngVsAxial_Strain", xlog=True),
    _xy("e50_strain_both", "Rock", "Youngs modulus vs axial strain (end plates / strain gauges)", "RUCS_YNG",
        "RUCS_STR", "RUCS_E50", STRAIN, E50, "LEGEND", "Chart_YngVsAxial_EndPlatesStrain", xlog=True),
    *_vs("e50_ep", "Rock", "Youngs modulus (end plates)", "RUCS_WETH", "RUCS_LRE50", E50, "WETH_GEOL",
         "Chart_YngVsAxial_EndPlates{}"),
    *_vs("e50_sg", "Rock", "Youngs modulus (strain gauges)", "RUCS_WETH", "RUCS_SRE50", E50, "WETH_GEOL",
         "Chart_YngVsAxial_Strains{}"),
    *_vs("e50_both", "Rock", "Youngs modulus (end plates / strain gauges)", "RUCS_YNG", "RUCS_E50", E50,
         "LEGEND", "Chart_YngVsAxial_EP_Strain{}"),
    *_vs("rqd", "Rock", "RQD", "CORE", "CORE_RQD", "RQD (%)", "GEOL_LEG_C", "Chart_RQDvs{}"),

    # ---- Weathering (Tables_Rock bar charts)
    FigureSpec("weth_dist", "Weathering", "Induration distribution", "WETH", kind="class_distribution",
               params=dict(cls="WETH_WETH_C", classes=["H1", "H2", "H3", "H4", "H5"]), legacy="Chart 6"),
    FigureSpec("weth_dist_cl", "Weathering", "Induration distribution incl. core loss", "WETH_CL",
               kind="class_distribution", params=dict(cls="WETH_WETH_C",
                                                      classes=["H0", "H1", "H2", "H3", "H4", "H5"]),
               legacy="Chart 16"),
    FigureSpec("weth_dist_geol", "Weathering", "Induration distribution per geology unit", "WETH",
               kind="class_distribution", params=dict(cls="WETH_WETH_C", classes=["H1", "H2", "H3", "H4", "H5"],
                                                      by_geology=True), legacy="Chart 5"),
    FigureSpec("weth_dist_geol_cl", "Weathering", "Induration distribution per geology unit incl. core loss",
               "WETH_CL", kind="class_distribution",
               params=dict(cls="WETH_WETH_C", classes=["H0", "H1", "H2", "H3", "H4", "H5"], by_geology=True),
               legacy="Chart 15"),
    FigureSpec("weth_level", "Weathering", "Induration distribution vs level", "WETH", kind="class_vs_level",
               params=dict(cls="WETH_WETH_C", classes=["H1", "H2", "H3", "H4", "H5"]), legacy="Chart 14"),
    FigureSpec("weth_level_cl", "Weathering", "Induration distribution vs level incl. core loss", "WETH_CL",
               kind="class_vs_level", params=dict(cls="WETH_WETH_C",
                                                  classes=["H0", "H1", "H2", "H3", "H4", "H5"]),
               legacy="Chart 17"),
]

BY_ID = {f.id: f for f in FIGURES}
SECTIONS = ["Soil", "Rock", "Weathering"]
