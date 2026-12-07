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


def test_unstyled_category_is_legacy_black_square():
    s = styles.marker_styles("WETH_GEOL", ["H9 - NOPE"])["H9 - NOPE"]
    assert (s.fill, s.edge, s.marker, s.size) == ("#000000", "#000000", "s", 15)


def test_series_order_is_alphabetical_like_excel_sort():
    assert styles.order_categories("GEOL_LEG_C", ["ML", "bz", "FYL", None]) == ["bz", "FYL", "ML"]


def test_psd_line_styles():
    looks = styles.psd_styles(["FYG", "DG", "NOPE"])
    assert looks["FYG"].dashes == (4, 3, 1, 3) and looks["FYG"].width == 1.4  # dash-dot
    assert looks["DG"].cap == "round"                                          # round dot
    assert looks["NOPE"].colour == "#B4B4B4" and looks["NOPE"].dashes is None  # legacy fallback
