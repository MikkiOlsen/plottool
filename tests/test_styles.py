"""The figures must use exactly the legacy tool's styles (colours as Excel reports them)."""

from plottool.figures import styles


def test_colours_are_excels_own_values():
    # theme colours with tints, as Excel renders them (Range.Interior.Color)
    geol = styles.config()["GEOL_LEG_C"]
    assert geol["PL"]["fill"] == "#0070C0" and geol["PL"]["edge"] == "#A9D08E"
    assert geol["FYM"]["edge"] == "#757171"
    assert styles.config()["point_cloud"] == "#D9D9D9"


def test_known_category_styles():
    s = styles.marker_styles("LEGEND", ["BZ - Dry"])["BZ - Dry"]
    assert (s.fill, s.edge, s.marker, s.size) == ("#FFFFFF", "#0070C0", "^", 6)


def test_unstyled_categories_get_distinct_default_colours():
    looks = styles.marker_styles("WETH_GEOL", ["H2 - K", "H2 - KSK1", "H3 - K", "H4 - K"])
    assert looks["H2 - KSK1"].fill == "#0070C0"  # style rows still win
    unstyled = [looks[v] for v in ("H2 - K", "H3 - K", "H4 - K")]
    assert [s.fill for s in unstyled] == ["#1F77B4", "#FF7F0E", "#2CA02C"]  # matplotlib C0, C1, C2
    assert all(s.edge == s.fill and s.marker == "o" and s.size == 6 for s in unstyled)


def test_series_order_is_alphabetical_like_excel_sort():
    assert styles.order_categories("GEOL_LEG_C", ["ML", "bz", "FYL", None]) == ["bz", "FYL", "ML"]


def test_psd_line_styles():
    looks = styles.psd_styles(["FYG", "DG", "NOPE"])
    assert looks["FYG"].dashes == (4, 3, 1, 3) and looks["FYG"].width == 1.4  # dash-dot
    assert looks["DG"].cap == "round"                                          # round dot
    assert looks["NOPE"].colour == "#B4B4B4" and looks["NOPE"].dashes is None  # legacy fallback
