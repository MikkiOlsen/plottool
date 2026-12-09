"""Side-by-side images of every legacy chart (left) and the same figure from this tool (right),
both drawn from the same AGS export, at the same scale.

    uv run python tools/compare_figures.py data/demo-export.xlsx out/legacy-format out/compare

out/legacy-format holds the legacy charts as PNG (tools/legacy_chart_format.py on a workbook
that tools/legacy_run.py filled from the same export).
"""

import sys
from pathlib import Path

import matplotlib
import matplotlib.image as mpimg
from matplotlib.figure import Figure

matplotlib.use("Agg")

from plottool import report  # noqa: E402
from plottool.data.db import connection  # noqa: E402
from plottool.figures import catalog  # noqa: E402


def main(export: Path, legacy_dir: Path, out: Path, ids=None) -> None:
    out.mkdir(parents=True, exist_ok=True)
    with connection(f"xlsx:///{export}") as conn:
        raw = report.load(conn, "")
    data = report.calculate(raw)
    jobs = {}
    for j in report.figure_jobs(data, ids, legacy_filter=False):  # legacy runs: no "Apply filter" (bug 7)
        jobs.setdefault(j.spec_id, j)  # per-unit charts: compare the first unit (the legacy chart shows one)
    for spec in catalog.FIGURES:
        job, legacy_png = jobs.get(spec.id), legacy_dir / f"{spec.legacy}.png"
        if job is None or not legacy_png.exists():
            continue
        old = mpimg.imread(legacy_png)
        h, w = old.shape[:2]
        fig = job.make(job.df, **job.kwargs)
        dpi = 72 * w / (fig.get_figwidth() * 72)  # same pixel size as the legacy export
        new_png = out / f"{spec.id}.new.png"
        fig.savefig(new_png, dpi=dpi)
        new = mpimg.imread(new_png)
        both = Figure(figsize=(2 * w / 100 + 0.2, h / 100 + 0.3), dpi=100)
        for i, (img, label) in enumerate(((old, f"Excel: {spec.legacy}"), (new, f"New: {spec.id}"))):
            ax = both.add_axes((i * 0.5 + 0.005, 0, 0.49, 0.93))
            ax.imshow(img)
            ax.set_axis_off()
            both.text(i * 0.5 + 0.25, 0.97, label, ha="center", va="center", fontsize=9)
        both.savefig(out / f"{spec.id}.png")
        new_png.unlink()
    pages = "\n".join(f'<h2>{spec.title} <small>({spec.id} / Excel: {spec.legacy})</small></h2>'
                       f'<img src="{spec.id}.png" alt="{spec.id}">'
                       for spec in catalog.FIGURES if (out / f"{spec.id}.png").exists())
    (out / "index.html").write_text(
        "<!doctype html><meta charset='utf-8'><title>Excel vs new figures</title>"
        "<style>body{font:14px Segoe UI,Arial;margin:16px;max-width:1800px}img{width:100%;border:1px solid #ddd}"
        "small{color:#666;font-weight:normal}</style><h1>Legacy Excel chart (left) and new figure (right)</h1>"
        + pages, encoding="utf-8")
    print(f"side-by-side images in {out} (open index.html)")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4].split(",") if len(sys.argv) > 4 else None)
