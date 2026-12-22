"""Write a few random AGS exports from the hypothesis strategy (tests/strategies.py), to run
through the legacy Excel tool (tools/legacy/legacy_run.py) and compare (tools/legacy/legacy_compare.py).

    uv run python tools/legacy/hypothesis_exports.py data/hypothesis 3 [first seed]

Reproducible: the same seed gives the same files. Only "rich" examples are kept (several
boreholes, data in every group), so each legacy run exercises every chart and table.
"""

import sys
from pathlib import Path

from hypothesis import HealthCheck, Phase, given, seed, settings

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
from legacy_export import write_legacy_export
from strategies import ags_export

NEEDED = ["GEOL", "WETH", "LNMC", "LLPL", "ISPT", "IVAN", "IDEN", "GRAG", "RUCS", "RDEN", "RTEN", "RWCO", "CORE"]


def main(out: Path, count: int, start_seed: int = 1) -> None:
    written: list[Path] = []

    def rich(tables) -> bool:
        return len(tables["LOCA"]) >= 3 and all(len(tables.get(g, [])) >= 3 for g in NEEDED)

    for s in range(start_seed, start_seed + 10_000):
        if len(written) == count:
            break

        @seed(s)
        @settings(
            max_examples=200,
            phases=[Phase.generate],
            database=None,
            deadline=None,
            suppress_health_check=list(HealthCheck),
        )
        @given(ags_export())
        def draw(tables):  # called right below, so s is this iteration's seed
            if rich(tables) and len(written) < count and not any(p.stem.endswith(f"-{s}") for p in written):  # noqa: B023
                written.append(write_legacy_export(out / f"hypothesis-{s}.xlsx", tables))  # noqa: B023

        draw()
    for p in written:
        print(p)


if __name__ == "__main__":
    main(Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 3, int(sys.argv[3]) if len(sys.argv) > 3 else 1)
