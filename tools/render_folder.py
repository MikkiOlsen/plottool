import argparse
import json
import sys
import time
from pathlib import Path

from plottool import report
from plottool.data import queries
from plottool.data.db import connection
from plottool.tables import stats
from plottool.tables.export import to_xlsx


def workbooks(folder: Path, out: Path) -> list[Path]:
    return sorted(p for p in folder.rglob("*.xlsx")
                  if not p.name.startswith("~$") and not p.resolve().is_relative_to(out.resolve()))


def render_file(path: Path, dest: Path, formats, pool, axes=None, tables=False, figure_ids=None) -> int | None:
    with connection(f"xlsx:///{path}") as conn:
        if not conn.sheets & set(queries.GROUPS):
            return None
        raw = report.load(conn, queries.projects(conn)["PROJ_ID"][0])
    data = report.calculate(raw)
    jobs = report.figure_jobs(data, figure_ids, axes=axes)
    if pool:
        figures = dict(pool.map(report.render, jobs, [formats] * len(jobs)))
    else:
        figures = dict(report.render(job, formats) for job in jobs)
    dest.mkdir(parents=True, exist_ok=True)
    for name, files in figures.items():
        for fmt, content in files.items():
            (dest / f"{name}.{fmt}").write_bytes(content)
    if tables:
        (dest / "tables.xlsx").write_bytes(to_xlsx([(spec.title, df) for spec, df in report.tables(data, raw)],
                                                   stats.NOTE))
    return len(figures)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Render the figures of every AGS export workbook (.xlsx) in a folder and its subfolders.")
    parser.add_argument("folder", type=Path, help="folder to search for .xlsx export workbooks")
    parser.add_argument("out", type=Path, help="folder to write the figures to")
    parser.add_argument("--formats", default="svg,png")
    parser.add_argument("--workers", type=int, default=2, help="figure render processes")
    parser.add_argument("--tables", action="store_true", help="also write tables.xlsx for each workbook")
    parser.add_argument("--axes", type=Path, help="JSON file with your own axis settings per figure name "
                                                  "(as plottool render --axes), used for every workbook")
    args = parser.parse_args()
    if not args.folder.is_dir():
        parser.error(f"not a folder: {args.folder}")
    formats = tuple(args.formats.split(","))
    axes = json.loads(args.axes.read_text(encoding="utf-8")) if args.axes else None

    paths = workbooks(args.folder, args.out)
    print(f"Found {len(paths)} workbooks in {args.folder}")
    failed, skipped = [], []
    pool = report.process_pool(args.workers) if args.workers > 1 else None
    try:
        for i, path in enumerate(paths, 1):
            rel = path.relative_to(args.folder)
            dest = args.out / rel.parent / path.stem
            start = time.perf_counter()
            try:
                n = render_file(path, dest, formats, pool, axes, args.tables)
            except Exception as e:
                failed.append(rel)
                print(f"[{i}/{len(paths)}] {rel}: FAILED ({type(e).__name__}: {e})")
                continue
            if n is None:
                skipped.append(rel)
                print(f"[{i}/{len(paths)}] {rel}: skipped, no AGS group sheets")
                continue
            print(f"[{i}/{len(paths)}] {rel}: {n} figures -> {dest} ({time.perf_counter() - start:.1f} s)")
    finally:
        if pool:
            pool.shutdown()
    print(f"Done: {len(paths) - len(failed) - len(skipped)} of {len(paths)} workbooks rendered"
          + (f", {len(skipped)} skipped" if skipped else ""))
    if failed:
        print("Failed:\n  " + "\n  ".join(map(str, failed)))
        sys.exit(1)


if __name__ == "__main__":
    main()
