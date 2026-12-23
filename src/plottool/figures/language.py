"""The text in the figures, in English or Danish.

The legacy charts are English, except the level charts of the vane test and the moisture content
of soil, which are Danish. ENGLISH gives those in English; DANISH gives every English text in Danish
(tests/test_calc_and_figures.py checks that every figure's texts are in it).
"""

import re
from typing import Literal

Lang = Literal["en", "da"]
LANGUAGES: tuple[Lang, ...] = ("en", "da")

# the Danish texts of the legacy charts, as the English charts say them
ENGLISH = {
    "Vingeforsøg": "Vane test results",
    "Vingestyrke (kPa)": "Undisturbed Vane Shear Strength (kPa)",
    "Vandindhold": "Moisture content of soil",
    "Vandindhold (%)": "Moisture content (%)",
    "Kote  (m DVR90)": "Level (m DVR90)",
}

DANISH = {
    # axes shared by many charts
    "Level (m DVR90)": "Kote (m DVR90)",
    "Depth (m b.g.)": "Dybde (m u.t.)",
    "Moisture content (%)": "Vandindhold (%)",
    "Density (kN/m3)": "Rumvægt (kN/m3)",
    "(%)": "(%)",
    # soil
    "Standard Penetration Test": "SPT-forsøg",
    "Standard Penetration Test, SPT N [-]": "SPT N-værdi [-]",
    "Vane test results": "Vingeforsøg",
    "Undisturbed Vane Shear Strength (kPa)": "Vingestyrke (kPa)",
    "Moisture content of soil": "Vandindhold",
    "Liquid Limit [%]": "Flydegrænse [%]",
    "Plasticity Index [%]": "Plasticitetsindeks [%]",
    "Sieve size [mm]": "Kornstørrelse [mm]",
    "Percentage passing [%]": "Gennemfald [%]",
    "Clay": "Ler",
    "Silt": "Silt",
    "Sand": "Sand",
    "Gravel": "Grus",
    "Fine": "Fin",
    "Medium": "Mellem",
    "Coarse": "Grov",
    # rock
    "UCS vs Bulk Density": "UCS vs. densitet",
    "UCS vs Level": "UCS vs. kote",
    "UCS vs Depth": "UCS vs. dybde",
    "UCS vs Moisture Content": "UCS vs. vandindhold",
    "UCS (MPa)": "UCS (MPa)",
    "Unconfined Compressive Strength (Mpa)": "Enaksial trykstyrke (MPa)",
    "Bulk Density (Mg/m3)": "Densitet (Mg/m3)",
    "Moisture content of rock (RUCS)": "Vandindhold i bjergart (RUCS)",
    "Moisture content of rock (RWCO)": "Vandindhold i bjergart (RWCO)",
    "Density of Rock - Geophysical": "Rumvægt af bjergart - geofysisk",
    "Density of Rock (RDEN)": "Rumvægt af bjergart (RDEN)",
    "Bulk Density of Rock (RDEN)": "Rumdensitet af bjergart (RDEN)",
    "Bulk density (g/cm3)": "Rumdensitet (g/cm3)",
    "Density of Rock (RUCS)": "Rumvægt af bjergart (RUCS)",
    "Brazilian Tensile Strength vs Level": "Spaltetrækstyrke vs. kote",
    "Brazilian Tensile Strength vs Depth": "Spaltetrækstyrke vs. dybde",
    "Brazilian Tensile Strength vs Moisture content": "Spaltetrækstyrke vs. vandindhold",
    "Brazilian Tensile Strength vs Bulk density": "Spaltetrækstyrke vs. rumvægt",
    "Brazile tensile strength (MPa)": "Spaltetrækstyrke (MPa)",
    "Brazilian tensile strength (MPa)": "Spaltetrækstyrke (MPa)",
    "Bulk density (kN/m3)": "Rumvægt (kN/m3)",
    "Youngs modulus vs. Axial strain (End plates)": "Elasticitetsmodul vs. aksial tøjning (endeplader)",
    "Youngs modulus vs. Axial strain (Strain gauges)": "Elasticitetsmodul vs. aksial tøjning (tøjningsmålere)",
    "Youngs modulus vs. Axial strain (End plates /Strain gauges)": (
        "Elasticitetsmodul vs. aksial tøjning (endeplader / tøjningsmålere)"
    ),
    "Youngs modulus vs. Axial strain (End plates / Strain gauges)": (
        "Elasticitetsmodul vs. aksial tøjning (endeplader / tøjningsmålere)"
    ),
    "Youngs modulus E50 (Mpa)": "Elasticitetsmodul E50 (MPa)",
    "Axial strain (%)": "Aksial tøjning (%)",
    "RQD vs Level": "RQD vs. kote",
    "RQD vs Depth": "RQD vs. dybde",
    # weathering
    "Induration Distribution - ": "Fordeling af hærdningsgrad - ",
    "Induration distribution vs. level": "Fordeling af hærdningsgrad vs. kote",
    "Induration vs. level": "Hærdningsgrad vs. kote",
    "Induration class": "Hærdningsgrad",
    "Unit Thickness Percentage [%]": "Andel af lagtykkelse [%]",
    "Core Loss": "Kernetab",
    "Class": "Klasse",
    # drawn by the tool itself
    "Legend": "Forklaring",
    "Background": "Baggrund",
    "No data for the current selection": "Ingen data for det valgte",
}


def text(s: str, lang: Lang) -> str:
    """A text of the figures (a legacy chart's, or the tool's own) in `lang`, with cubed units
    superscripted: g/cm3 -> g/cm³."""
    english = ENGLISH.get(s, s)
    return re.sub(r"\b(c?m)3\b", r"\1³", english if lang == "en" else DANISH.get(english, english))
