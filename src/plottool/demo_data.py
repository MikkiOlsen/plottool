"""Synthetic stand-in for the gINT SQL database, for development without real data.

Tables follow the AGS groups the legacy Excel tool used. The values are random and mean
nothing; never put real project data in the repository.
"""

import math
import random
import sqlite3
from pathlib import Path

SAMPLE_COLS = "PROJ_ID TEXT, LOCA_ID TEXT, SAMP_TOP REAL, SAMP_REF TEXT, SAMP_TYPE TEXT, SAMP_ID TEXT, SPEC_REF TEXT, SPEC_DPTH REAL"

SCHEMA = f"""
CREATE TABLE PROJ (PROJ_ID TEXT PRIMARY KEY, PROJ_NAME TEXT);
CREATE TABLE LOCA (PROJ_ID TEXT, LOCA_ID TEXT, LOCA_FDEP REAL, LOCA_STAR TEXT,
                   LOCA_LOCX REAL, LOCA_LOCY REAL, LOCA_LOCZ REAL);
CREATE TABLE GEOL (PROJ_ID TEXT, LOCA_ID TEXT, GEOL_TOP REAL, GEOL_BASE REAL, GEOL_DESC TEXT,
                   GEOL_LEG TEXT, GEOL_GEOL TEXT, GEOL_GEO2 TEXT);
CREATE TABLE WETH (PROJ_ID TEXT, LOCA_ID TEXT, WETH_TOP REAL, WETH_BASE REAL, WETH_WETH INTEGER);
CREATE TABLE CORE (PROJ_ID TEXT, LOCA_ID TEXT, CORE_TOP REAL, CORE_BASE REAL,
                   CORE_PREC REAL, CORE_SREC REAL, CORE_RQD REAL);
CREATE TABLE FRAC (PROJ_ID TEXT, LOCA_ID TEXT, FRAC_FROM REAL, FRAC_TO REAL, FRAC_FI INTEGER);
CREATE TABLE ISPT (PROJ_ID TEXT, LOCA_ID TEXT, ISPT_TOP REAL, ISPT_NVAL REAL);
CREATE TABLE IVAN (PROJ_ID TEXT, LOCA_ID TEXT, IVAN_DPTH REAL, IVAN_TYPE TEXT, IVAN_IVAN REAL, IVAN_IVAR REAL);
CREATE TABLE IDEN (PROJ_ID TEXT, LOCA_ID TEXT, IDEN_DPTH REAL, IDEN_BUW REAL);
CREATE TABLE LNMC ({SAMPLE_COLS}, LNMC_MC REAL);
CREATE TABLE LLPL ({SAMPLE_COLS}, LLPL_LL REAL, LLPL_PL REAL, LLPL_PI REAL);
CREATE TABLE GRAG ({SAMPLE_COLS}, GRAG_GRAV REAL, GRAG_SAND REAL, GRAG_SILT REAL, GRAG_CLAY REAL, GRAG_FINE REAL);
CREATE TABLE GRAT ({SAMPLE_COLS}, GRAT_SIZE REAL, GRAT_PERP REAL);
CREATE TABLE RUCS ({SAMPLE_COLS}, RUCS_MC REAL, RUCS_UCS REAL, RUCS_BDEN REAL, RUCS_BUW REAL, RUCS_DUW REAL,
                   RUCS_LRE50 REAL, RUCS_LSTR REAL, RUCS_SRE50 REAL, RUCS_SSTR REAL);
CREATE TABLE RDEN ({SAMPLE_COLS}, RDEN_MC REAL, RDEN_BDEN REAL, RDEN_DDEN REAL, RDEN_BUW REAL, RDEN_DUW REAL);
CREATE TABLE RTEN ({SAMPLE_COLS}, RTEN_MC REAL, RTEN_TENS REAL, RTEN_BDEN REAL);
CREATE TABLE RWCO ({SAMPLE_COLS}, RWCO_MC REAL);
"""

SIZES = {
    "small": {"projects": 1, "boreholes": 6},
    "large": {"projects": 3, "boreholes": 40},
}

# Soil layers from the top: (legend code, description, min thickness, max thickness)
SOIL_LAYERS = [
    ("FYL", "Fyld, ler", 0.3, 1.5),
    ("PS", "Postglacialt sand", 0.5, 3.0),
    ("PL", "Postglacialt ler", 0.5, 3.0),
    ("ML", "Moræneler", 2.0, 6.0),
    ("MS", "Morænesand", 1.0, 4.0),
]
ROCK_CODES = ["BZ", "CR", "BZ", "CR", "FLINT"]  # bryozoan limestone, chalk, flint bands
GRAT_SIZES = [0.002, 0.0063, 0.02, 0.063, 0.125, 0.25, 0.5, 1.0, 2.0, 4.0, 8.0, 16.0, 31.5, 63.0]
SOIL_PROPS = {  # water content %, d50 mm, plastic?
    "FYL": (18, 0.05, True), "PS": (15, 0.3, False), "PL": (28, 0.01, True),
    "ML": (13, 0.03, True), "MS": (10, 0.4, False),
}


def make_demo_db(path: Path, size: str = "small", seed: int = 1) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    rng = random.Random(seed)
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    for p in range(1, SIZES[size]["projects"] + 1):
        proj = f"DEMO-{p:03d}"
        con.execute("INSERT INTO PROJ VALUES (?, ?)", (proj, f"Demoprojekt {p}"))
        for b in range(1, SIZES[size]["boreholes"] + 1):
            Borehole(con, rng, proj, f"B{b:03d}").build()
    con.commit()
    con.close()
    return path


# The legacy import reads a sheet named after each of its datasets, not after the AGS group
# (modImportData.fncGetgINTData), so these copies must be in the export for those charts to work.
LEGACY_SHEET_COPIES = {"RUCS_WETH": "RUCS", "RUCS_GEO": "RUCS", "RUCS_YNG": "RUCS", "RUCS_DEN": "RUCS",
                       "RDEN_DEN": "RDEN", "WETH_CL": "WETH"}

# Columns the export has besides those this tool reads (sheet -> column -> value(row, row number)).
# The legacy Power Queries fail, leaving their pivot tables empty, if a column they type is
# missing: the standard AGS ones below, and on the RUCS copies two columns from the old gINT
# database (a real AGS export never has those, so the legacy RUCS tables are always empty).
_OLD_GINT = {"GintRecID": lambda row, n: n, "SAMP_Depth": lambda row, n: row.get("SAMP_TOP")}
EXPORT_EXTRA_COLUMNS = {
    "GRAG": {"GRAG_VCRE": lambda row, n: None},
    "FRAC": {"FRAC_REM": lambda row, n: None},
    "IDEN": {"IDEN_IDEN": lambda row, n: None if row.get("IDEN_BUW") is None else round(row["IDEN_BUW"] / 9.81, 2)},
    "RTEN": {"Bulk Density": lambda row, n: row.get("RTEN_BDEN")},  # the legacy sheet's name for it
    **{sheet: _OLD_GINT for sheet in ("RUCS_WETH", "RUCS_GEO", "RUCS_YNG", "RUCS_DEN")},
}


def make_demo_export(path: Path, boreholes: int = 4, seed: int = 7) -> Path:
    """Synthetic AGS 4.1 export workbook (one sheet per group, like the gINT/GeoGIS export), to
    run the legacy Excel tool and the new tool on exactly the same input.

    Random boreholes plus one hand-made borehole (E001) with the edge cases: values exactly on
    layer boundaries, a gap in the weathering log (core loss), depths without geology or
    weathering, missing E50/strain/density values, a flint band, styled and unstyled codes."""
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    proj = "DEMO-CMP"
    con.execute("INSERT INTO PROJ VALUES (?, ?)", (proj, "Synthetic comparison data"))
    rng = random.Random(seed)
    for b in range(1, boreholes + 1):
        Borehole(con, rng, proj, f"B{b:03d}").build()
    _edge_case_borehole(Borehole(con, rng, proj, "E001"))
    tables = {t: [dict(r) for r in con.execute(f"SELECT * FROM {t} ORDER BY rowid")]
              for t in ("PROJ", *_groups())}
    con.close()
    return write_export(path, tables)


def _groups() -> dict[str, list[str]]:
    from .data.queries import GROUPS

    return GROUPS


def write_export(path: Path, tables: dict[str, list[dict]]) -> Path:
    """Write AGS groups (group -> rows as dicts) as an export workbook in the gINT/GeoGIS layout:
    one sheet per group, AGS column order, plus the sheets and columns the legacy tool needs."""
    import xlsxwriter

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    sheets = {"PROJ": ["PROJ_ID", "PROJ_NAME"], **_groups()}
    with xlsxwriter.Workbook(path) as wb:
        bold = wb.add_format({"bold": True})
        for sheet, source in [*((g, g) for g in sheets), *LEGACY_SHEET_COPIES.items()]:
            extra = EXPORT_EXTRA_COLUMNS.get(sheet, {})
            cols = [*sheets[source], *extra]
            ws = wb.add_worksheet(sheet)
            ws.write_row(0, 0, cols, bold)
            for r, row in enumerate(tables.get(source, []), start=1):
                for c, col in enumerate(cols):
                    value = extra[col](row, r) if col in extra else row.get(col)
                    if value is not None:
                        ws.write(r, c, value)
    return path


def _edge_case_borehole(b: "Borehole") -> None:
    b.insert("LOCA", 10.0, "2026-01-01", 700500.0, 6170500.0, 1.5)  # low ground: negative levels
    for top, base, desc, leg, geol in [
        (0.0, 1.0, "Fyld, ler", "FYL", "SOIL"),
        (1.0, 3.0, "Moræneler", "ML", "SOIL"),
        (3.0, 6.0, "Kalk BZ", "BZ", "ROCK"),
        (6.0, 6.2, "FLINT", "FLINT", "FLINT"),
        (6.2, 8.0, "Kalk KSK1", "KSK1", "ROCK"),   # has WETH_GEOL styles in the legacy Settings
        (8.0, 9.0, "Ukendt", "ZZ", "ROCK"),        # no style anywhere: fallback marker
    ]:                                             # 9-10 m: no geology logged -> NA
        b.insert("GEOL", top, base, desc, leg, geol, leg[:1])
    for top, base, weth in [(3.0, 4.5, 2), (5.0, 6.2, 3), (6.2, 8.0, 4)]:  # 4.5-5.0: core loss
        b.insert("WETH", top, base, weth)
    for top, base, rqd, fi in [(3.0, 4.5, 40, 2), (4.5, 6.0, 0, 5), (6.0, 7.5, 75, 1), (7.5, 9.0, 55, 3)]:
        b.insert("CORE", top, base, min(100, rqd + 30), min(100, rqd + 15), rqd)
        b.insert("FRAC", top, base, fi)

    for d, mc in [(0.0, 21.3), (1.0, 14.2), (2.95, 12.8), (3.0, 13.1), (9.5, 17.0)]:  # top, boundaries, NA
        b.sample("LNMC", d, mc)
    b.sample("LLPL", 1.0, 32.5, 15.5, 17.0)
    b.sample("LLPL", 2.0, 28.0, 14.0, 14.0)
    for d, n in [(1.0, 9), (2.0, 14), (3.0, 31)]:
        b.insert("ISPT", d, n)
    for d, cu in [(0.5, 35), (1.0, 62), (2.5, 85), (3.0, 140)]:  # levels 1, 0.5, -1, -1.5: band edges
        b.insert("IVAN", d, "IVAN", cu, round(cu * 0.4))
    b.psd(1.5, 0.03, True)

    #          depth  mc    ucs   bden  buw   duw   lre50  lstr   sre50  sstr
    rucs = [(3.0, 22.0, 9.5, 2.05, 20.1, 17.4, 2800, 0.51, 4100, 0.35),   # top of rock, H2 starts
            (4.5, 24.1, 6.2, 1.98, 19.4, 16.6, None, None, 2500, 0.37),  # end of H2: no end-plate E50
            (4.7, 25.0, 3.1, None, None, 16.0, 900, 0.52, 1500, 0.31),   # core loss gap -> NA; no bulk
            (6.2, 18.3, 15.4, 2.21, 21.7, 19.3, 4400, 0.52, 7000, 0.33),  # flint/KSK1 and H3/H4 boundary
            (7.0, 20.5, 11.0, 2.10, 20.6, 18.0, 3000, 0.55, None, None),  # no strain gauges
            (8.5, 26.0, 2.4, 1.90, 18.6, 15.5, 600, 0.6, 950, 0.38),      # ZZ, no weathering -> NA
            (9.5, 27.2, 1.8, 1.85, 18.1, 15.1, 450, 0.6, 700, 0.39)]      # no geology -> NA
    for d, *values in rucs:
        b.sample("RUCS", d, *values)
    for d, mc, bden in [(3.5, 23.0, 2.02), (6.1, 15.0, 2.40), (8.5, 26.0, 1.88)]:
        b.sample("RDEN", d, mc, bden, round(bden * 0.85, 2), round(bden * 9.81, 1), round(bden * 0.85 * 9.81, 1))
    for d, mc, tens, buw in [(4.0, 22.5, 1.1, 20.0), (6.2, 18.0, 2.0, 21.5), (8.6, 26.5, 0.3, 18.5)]:
        b.sample("RTEN", d, mc, tens, buw)
    for d, mc in [(3.2, 22.8), (5.5, 24.0), (7.7, 19.9), (9.2, 27.5)]:
        b.sample("RWCO", d, mc)
    for i in range(30, 95, 5):
        b.insert("IDEN", i / 10, round(18.5 + (i % 20) / 10, 2))


class Borehole:
    def __init__(self, con, rng, proj, loca):
        self.con, self.rng, self.proj, self.loca = con, rng, proj, loca
        self.n_samples = 0

    def insert(self, table, *values):
        marks = ",".join("?" * (len(values) + 2))
        self.con.execute(f"INSERT INTO {table} VALUES ({marks})", (self.proj, self.loca, *values))

    def sample(self, table, depth, *values):
        self.n_samples += 1
        ref = str(self.n_samples)
        samp_id = f"{self.loca}-{ref}"
        self.insert(table, depth, ref, "U", samp_id, "1", depth, *values)
        return samp_id

    def build(self):
        rng = self.rng
        layers, depth = [], 0.0
        for code, desc, tmin, tmax in SOIL_LAYERS:
            if code in ("PS", "MS") and rng.random() < 0.3:
                continue  # not every layer is present everywhere
            base = round(depth + rng.uniform(tmin, tmax), 2)
            layers.append((depth, base, code, desc, "soil"))
            depth = base
        rock_top = depth
        final = round(rock_top + rng.uniform(10, 25), 2)
        while depth < final:
            code = rng.choice(ROCK_CODES)
            base = round(min(final, depth + (rng.uniform(0.1, 0.4) if code == "FLINT" else rng.uniform(1, 5))), 2)
            layers.append((depth, base, code, "FLINT" if code == "FLINT" else f"Kalk {code}", "rock"))
            depth = base

        gl = round(rng.uniform(2, 25), 2)
        self.insert("LOCA", final, "2026-01-01", round(700000 + rng.uniform(0, 2000), 1),
                    round(6170000 + rng.uniform(0, 2000), 1), gl)
        for top, base, code, desc, kind in layers:
            geol = "FLINT" if code == "FLINT" else kind.upper()  # flint rule works on GEOL_GEOL
            self.insert("GEOL", top, base, desc, code, geol, code[:1])

        for top, base, code, _desc, kind in layers:
            if kind == "soil":
                self.soil_layer(top, base, code)
        self.rock(rock_top, final, layers)

    def soil_layer(self, top, base, code):
        rng = self.rng
        w0, d50, plastic = SOIL_PROPS[code]
        d = top + 0.5
        while d < base:
            w = max(3.0, rng.gauss(w0, w0 * 0.2))
            self.sample("LNMC", round(d, 2), round(w, 1))
            if plastic and rng.random() < 0.5:
                pl_ = max(8.0, rng.gauss(w0 * 0.8, 3))
                ll = pl_ + rng.uniform(5, 40)
                self.sample("LLPL", round(d, 2), round(ll, 1), round(pl_, 1), round(ll - pl_, 1))
            if rng.random() < 0.35:
                self.psd(round(d, 2), d50 * math.exp(rng.gauss(0, 0.6)), plastic)
            if rng.random() < 0.6:
                n = max(1, round(rng.gauss(8 + 2 * d, 4)))
                self.insert("ISPT", round(d, 2), n)
            if plastic:
                cu = max(10.0, rng.gauss(40 + 15 * d, 20))
                self.insert("IVAN", round(d + 0.2, 2), "IVAN", round(cu, 0), round(cu * rng.uniform(0.2, 0.5), 0))
            d += 1.0

    def psd(self, depth, d50, plastic):
        spread = 1.6 if plastic else 0.8
        passing = [100 / (1 + math.exp(-(math.log(s) - math.log(d50)) / spread)) for s in GRAT_SIZES]
        samp_id = self.sample("GRAG", depth, round(100 - passing[GRAT_SIZES.index(2.0)], 1),
                              round(passing[GRAT_SIZES.index(2.0)] - passing[GRAT_SIZES.index(0.063)], 1),
                              round(passing[GRAT_SIZES.index(0.063)] - passing[0], 1),
                              round(passing[0], 1), round(passing[GRAT_SIZES.index(0.063)], 1))
        for size, perp in zip(GRAT_SIZES, passing):
            self.insert("GRAT", depth, str(self.n_samples), "U", samp_id, "1", depth, size, round(perp, 1))

    def rock(self, top, final, layers):
        rng = self.rng
        # Weathering (induration) intervals H1..H5, with occasional gaps = core loss
        d = top
        while d < final:
            base = round(min(final, d + rng.uniform(0.3, 2.5)), 2)
            if rng.random() > 0.1:
                self.insert("WETH", d, base, rng.choice([1, 2, 2, 3, 3, 4, 5]))
            d = base
        # Core runs and fracture intervals
        d = top
        while d < final:
            base = round(min(final, d + 1.5), 2)
            rqd = max(0.0, min(100.0, rng.gauss(55, 25)))
            self.insert("CORE", d, base, round(min(100, rqd + 30), 0), round(min(100, rqd + 15), 0), round(rqd, 0))
            self.insert("FRAC", d, base, rng.choice([1, 2, 3, 3, 4, 5]))
            d = base

        def code_at(depth):
            return next((c for t, b, c, _, _ in layers if t <= depth < b), "BZ")

        d = top + 0.5
        while d < final:
            strong = 3.0 if code_at(d) == "BZ" else 1.0
            ucs = math.exp(rng.gauss(math.log(4 * strong), 0.7))
            mc = max(5.0, rng.gauss(28 - 2 * math.log(ucs), 3))
            bden = max(1.4, rng.gauss(1.9 + 0.05 * math.log(ucs), 0.08))
            e_end = ucs * rng.uniform(150, 400)
            e_gauge = e_end * rng.uniform(1.2, 2.0)
            self.sample("RUCS", round(d, 2), round(mc, 1), round(ucs, 2), round(bden, 2), round(bden * 9.81, 1),
                        round((bden - mc / 100 * 0.6) * 9.81, 1), round(e_end, 0),
                        round(ucs / e_end * 100 * 1.5, 3), round(e_gauge, 0), round(ucs / e_gauge * 100 * 1.5, 3))
            if rng.random() < 0.7:
                self.sample("RDEN", round(d + 0.2, 2), round(mc, 1), round(bden, 2), round(bden * 0.85, 2),
                            round(bden * 9.81, 1), round(bden * 0.85 * 9.81, 1))
            if rng.random() < 0.6:
                self.sample("RTEN", round(d + 0.4, 2), round(mc, 1), round(ucs / rng.uniform(6, 12), 2),
                            round(bden * 9.81, 1))
            self.sample("RWCO", round(d + 0.6, 2), round(max(4.0, rng.gauss(mc, 2)), 1))
            d += rng.uniform(1.0, 2.5)
        if rng.random() < 0.3:  # geophysical density log in some boreholes
            d = top
            while d < final:
                self.insert("IDEN", round(d, 2), round(rng.gauss(19, 1.2), 2))
                d += 0.1
