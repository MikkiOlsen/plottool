"""Time each stage of one report run and log memory use.

    uv run plottool demo-db data/bench.sqlite --size large
    uv run python bench/benchmark.py --db sqlite:///data/bench.sqlite --workers 1 2 3

Peak memory is the main process only; worker processes are reported separately.
"""

import argparse
import time
from concurrent.futures import ProcessPoolExecutor

import psutil

t_start = time.perf_counter()
from plottool import report  # noqa: E402  (imported after the timer so import cost is measured)
from plottool.data.db import connection  # noqa: E402

IMPORT_SECONDS = time.perf_counter() - t_start
PROC = psutil.Process()


def mb(n_bytes: float) -> str:
    return f"{n_bytes / 2**20:7.0f} MB"


def row(stage: str, seconds: float, note: str = "") -> None:
    rss = PROC.memory_info().rss
    print(f"{stage:<28} {seconds:8.2f} s   RSS {mb(rss)}   {note}")


def timed(fn, *args, **kwargs):
    t = time.perf_counter()
    result = fn(*args, **kwargs)
    return result, time.perf_counter() - t


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default="sqlite:///data/demo.sqlite")
    parser.add_argument("--project", default="DEMO-001")
    parser.add_argument("--formats", default="svg,png")
    parser.add_argument("--workers", type=int, nargs="+", default=[1, 2])
    args = parser.parse_args()
    formats = tuple(args.formats.split(","))

    print(f"{'stage':<28} {'time':>10}   {'memory':>14}")
    row("import polars+matplotlib", IMPORT_SECONDS)

    with connection(args.db) as conn:
        raw, s = timed(report.load, conn, args.project)
    rows = sum(df.height for df in raw.values())
    row("query", s, f"{rows:,} rows")

    data, s = timed(report.calculate, raw)
    row("calculate", s)

    tables, s = timed(report.tables, data, raw)
    row("tables", s, f"{len(tables)} tables")

    jobs, s = timed(report.figure_jobs, data)
    row("prepare figure jobs", s, f"{len(jobs)} figures")

    for workers in args.workers:
        if workers <= 1:
            figures, s = timed(report.render_all, jobs, formats, 1)
            note = ""
        else:
            # Start the pool first so process start-up is timed separately from rendering.
            t = time.perf_counter()
            with ProcessPoolExecutor(max_workers=workers) as pool:
                list(pool.map(abs, range(workers)))
                startup = time.perf_counter() - t
                figures, s = timed(lambda: dict(pool.map(report.render, jobs, [formats] * len(jobs))))
                workers_rss = sum(c.memory_info().rss for c in PROC.children())
            note = f"+ {startup:.2f} s pool start, workers {mb(workers_rss).strip()} in total"
        size = sum(len(b) for files in figures.values() for b in files.values())
        row(f"render ({workers} worker{'s' * (workers > 1)})", s,
            f"{len(jobs) / s:5.1f} fig/s, {size / 2**20:.1f} MB output {note}")

    peak = getattr(PROC.memory_info(), "peak_wset", None)  # Windows only
    if peak:
        print(f"\nPeak memory (main process): {mb(peak).strip()}")


if __name__ == "__main__":
    main()
