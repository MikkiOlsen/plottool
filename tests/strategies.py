"""Hypothesis strategy for random AGS exports (group -> rows), as the gINT/GeoGIS export has them.

Depths and layer boundaries lie on a 5 cm grid, so samples often sit exactly on a layer
boundary, at the top of the hole or below the logged geology; the weathering log has gaps
(core loss); optional values (E50, strain, densities) are sometimes missing; geology codes
mix styled, unstyled and flint codes.
"""

from hypothesis import strategies as st

CODES = ["FYL", "PS", "PL", "ML", "MS", "BZ", "CR", "KSK1", "FLINT", "ZZ"]
GRAT_SIZES = [0.002, 0.063, 0.25, 2.0, 16.0, 63.0]
STEP = 0.05


def grid(k: int) -> float:
    return round(k * STEP, 2)


def value(lo: int, hi: int, decimals: int = 1):
    """A number between lo and hi with the given decimals (exact in the export as written)."""
    return st.integers(lo * 10**decimals, hi * 10**decimals).map(lambda i: round(i / 10**decimals, decimals))


def maybe(strategy):
    return st.one_of(st.none(), strategy, strategy, strategy)


@st.composite
def borehole(draw, loca: str) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    n_layers = draw(st.integers(1, 6))
    thickness = draw(st.lists(st.integers(1, 60), min_size=n_layers, max_size=n_layers))
    codes = draw(st.lists(st.sampled_from(CODES), min_size=n_layers, max_size=n_layers))
    tops = [0]
    for t in thickness:
        tops.append(tops[-1] + t)
    out["GEOL"] = [
        {
            "LOCA_ID": loca,
            "GEOL_TOP": grid(a),
            "GEOL_BASE": grid(b),
            "GEOL_DESC": code,
            "GEOL_LEG": code,
            "GEOL_GEOL": "FLINT" if code == "FLINT" else "ROCK",
            "GEOL_GEO2": code[:1],
        }
        for a, b, code in zip(tops, tops[1:], codes)
    ]
    hole_k = tops[-1] + draw(st.integers(0, 20))  # below the logged geology: NA
    elevation = grid(draw(st.integers(-200, 600)))
    out["LOCA"] = [
        {
            "LOCA_ID": loca,
            "LOCA_FDEP": grid(hole_k),
            "LOCA_STAR": "2026-01-01",
            "LOCA_LOCX": 700000.0 + draw(st.integers(0, 2000)),
            "LOCA_LOCY": 6170000.0 + draw(st.integers(0, 2000)),
            "LOCA_LOCZ": elevation,
        }
    ]

    # weathering: consecutive intervals, some left out (core loss)
    k = draw(st.sampled_from(tops))
    out["WETH"] = []
    for _ in range(draw(st.integers(0, 6))):
        length = draw(st.integers(1, 40))
        if draw(st.booleans()) or not out["WETH"]:
            out["WETH"].append(
                {
                    "LOCA_ID": loca,
                    "WETH_TOP": grid(k),
                    "WETH_BASE": grid(k + length),
                    "WETH_WETH": draw(st.integers(1, 5)),
                }
            )
        k += length
    k = 0
    out["CORE"], out["FRAC"] = [], []
    while k < hole_k:
        length = draw(st.integers(10, 40))
        rqd = draw(st.integers(0, 100))
        out["CORE"].append(
            {
                "LOCA_ID": loca,
                "CORE_TOP": grid(k),
                "CORE_BASE": grid(k + length),
                "CORE_PREC": float(min(100, rqd + 20)),
                "CORE_SREC": float(min(100, rqd + 10)),
                "CORE_RQD": float(rqd),
            }
        )
        out["FRAC"].append(
            {"LOCA_ID": loca, "FRAC_FROM": grid(k), "FRAC_TO": grid(k + length), "FRAC_FI": draw(st.integers(1, 5))}
        )
        k += length

    boundaries = sorted({*tops, hole_k, *(round(w["WETH_TOP"] / STEP) for w in out["WETH"])})
    depth = st.one_of(st.sampled_from(boundaries), st.integers(0, hole_k)).map(grid)

    def depths(max_size=4):
        return draw(st.lists(depth, max_size=max_size))

    def sample(group, i, d, **values):
        return {
            "LOCA_ID": loca,
            "SAMP_TOP": d,
            "SAMP_REF": str(i),
            "SAMP_TYPE": "U",
            "SAMP_ID": f"{loca}-{group}-{i}",
            "SPEC_REF": "1",
            "SPEC_DPTH": d,
            **values,
        }

    out["LNMC"] = [sample("LNMC", i, d, LNMC_MC=draw(value(3, 60))) for i, d in enumerate(depths())]
    out["LLPL"] = []
    for i, d in enumerate(depths(3)):
        pl_, pi = draw(value(8, 40)), draw(value(1, 50))
        out["LLPL"].append(sample("LLPL", i, d, LLPL_LL=round(pl_ + pi, 1), LLPL_PL=pl_, LLPL_PI=pi))
    out["ISPT"] = [{"LOCA_ID": loca, "ISPT_TOP": d, "ISPT_NVAL": float(draw(st.integers(1, 60)))} for d in depths()]
    out["IVAN"] = [
        {
            "LOCA_ID": loca,
            "IVAN_DPTH": d,
            "IVAN_TYPE": "IVAN",
            "IVAN_IVAN": float(draw(st.integers(5, 250))),
            "IVAN_IVAR": None,
        }
        for d in depths()
    ]
    out["IDEN"] = [{"LOCA_ID": loca, "IDEN_DPTH": d, "IDEN_BUW": draw(value(15, 24, 2))} for d in depths()]
    out["GRAG"], out["GRAT"] = [], []
    for i, d in enumerate(depths(2)):
        fines = draw(value(0, 100))
        out["GRAG"].append(
            sample(
                "GRAG",
                i,
                d,
                GRAG_GRAV=draw(value(0, 50)),
                GRAG_SAND=draw(value(0, 50)),
                GRAG_SILT=draw(value(0, 50)),
                GRAG_CLAY=draw(value(0, 50)),
                GRAG_FINE=fines,
            )
        )
        perp = sorted(draw(st.lists(value(0, 100), min_size=len(GRAT_SIZES), max_size=len(GRAT_SIZES))))
        out["GRAT"] += [sample("GRAG", i, d, GRAT_SIZE=s, GRAT_PERP=p) for s, p in zip(GRAT_SIZES, perp)]
    out["RUCS"] = []
    for i, d in enumerate(depths()):
        out["RUCS"].append(
            sample(
                "RUCS",
                i,
                d,
                RUCS_MC=draw(value(5, 40)),
                RUCS_UCS=draw(value(0, 40, 2).filter(bool)),
                RUCS_BDEN=draw(maybe(value(1, 3, 2))),
                RUCS_BUW=draw(maybe(value(15, 25))),
                RUCS_DUW=draw(maybe(value(12, 22))),
                RUCS_LRE50=draw(maybe(value(100, 9000, 0))),
                RUCS_LSTR=draw(maybe(value(0, 2, 3).filter(bool))),
                RUCS_SRE50=draw(maybe(value(100, 9000, 0))),
                RUCS_SSTR=draw(maybe(value(0, 2, 3).filter(bool))),
            )
        )
    out["RDEN"] = [
        sample(
            "RDEN",
            i,
            d,
            RDEN_MC=draw(value(5, 40)),
            RDEN_BDEN=draw(value(1, 3, 2)),
            RDEN_DDEN=draw(value(1, 3, 2)),
            RDEN_BUW=draw(maybe(value(15, 25))),
            RDEN_DUW=draw(maybe(value(12, 22))),
        )
        for i, d in enumerate(depths())
    ]
    out["RTEN"] = [
        sample(
            "RTEN",
            i,
            d,
            RTEN_MC=draw(value(5, 40)),
            RTEN_TENS=draw(value(0, 5, 2).filter(bool)),
            RTEN_BDEN=draw(maybe(value(15, 25))),
        )
        for i, d in enumerate(depths())
    ]
    out["RWCO"] = [sample("RWCO", i, d, RWCO_MC=draw(value(3, 40))) for i, d in enumerate(depths())]
    return out


@st.composite
def ags_export(draw) -> dict[str, list[dict]]:
    tables: dict[str, list[dict]] = {"PROJ": [{"PROJ_ID": "HYP", "PROJ_NAME": "Hypothesis data"}]}
    for b in range(draw(st.integers(1, 4))):
        for group, rows in draw(borehole(f"H{b + 1:02d}")).items():
            tables.setdefault(group, []).extend(rows)
    return tables
