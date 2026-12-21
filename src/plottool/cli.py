"""Command line entry point: `uv run plottool --help`."""

import argparse
import json
from pathlib import Path

from . import report
from .data import queries
from .data.db import connection
from .data.xlsx import AgsWorkbook
from .demo_data import SIZES, make_demo_db, make_demo_export
from .tables import stats
from .tables.export import to_xlsx


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="plottool")
    sub = parser.add_subparsers(dest="command", required=True)

    demo = sub.add_parser("demo-db", help="create a synthetic SQLite database for development")
    demo.add_argument("path", type=Path, nargs="?", default=Path("data/demo.sqlite"))
    demo.add_argument("--size", choices=SIZES, default="small")

    export = sub.add_parser("demo-export", help="create a synthetic AGS export (.xlsx), e.g. to try the "
                                                "upload in the web app (for the legacy Excel tool: "
                                                "tools/legacy/legacy_export.py)")
    export.add_argument("path", type=Path, nargs="?", default=Path("data/demo-export.xlsx"))
    export.add_argument("--boreholes", type=int, default=4)
    export.add_argument("--seed", type=int, default=7)

    run = sub.add_parser("render", help="render all figures and tables for one project into files")
    source = run.add_mutually_exclusive_group()
    source.add_argument("--db", default="sqlite:///data/demo.sqlite")
    source.add_argument("--file", type=Path, help="AGS export workbook (.xlsx) from the conversion tool, "
                                                  "the file the legacy tool imports")
    run.add_argument("--project", help="project id (default: DEMO-001, or the project in --file)")
    run.add_argument("--out", type=Path, default=Path("out"))
    run.add_argument("--formats", default="svg,png")
    run.add_argument("--workers", type=int, default=2)
    run.add_argument("--axes", type=Path, help="JSON file with your own axis settings per figure name, e.g. "
                     '{"ucs_bden": {"y_axis": {"min": 1, "max": "auto", "log": true}}}')

    serve = sub.add_parser("serve", help="start the web app")
    serve.add_argument("--db", help="database url, e.g. sqlite:///data/demo.sqlite "
                                    "(without it, the app works on uploaded export files only)")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--workers", type=int, default=2, help="figure render processes")

    args = parser.parse_args(argv)
    if args.command == "serve":
        import os

        import uvicorn

        if args.db:
            os.environ["PLOTTOOL_DB"] = args.db
        os.environ["PLOTTOOL_WORKERS"] = str(args.workers)
        print(f"Open http://{args.host}:{args.port}  (database: {args.db or 'none, upload export files'})")
        uvicorn.run("plottool.web.app:app", host=args.host, port=args.port)
        return
    if args.command == "demo-db":
        print(f"Created {make_demo_db(args.path, args.size)}")
    elif args.command == "demo-export":
        print(f"Created {make_demo_export(args.path, args.boreholes, args.seed)}")
    elif args.command == "render":
        formats = tuple(args.formats.split(","))
        url = f"xlsx:///{args.file}" if args.file else args.db
        with connection(url) as conn:
            project = args.project or (queries.projects(conn)["PROJ_ID"][0] if args.file else "DEMO-001")
            if args.file:
                _print_check(conn.check(queries.GROUPS))
            raw = report.load(conn, project)
        data = report.calculate(raw)
        axes = json.loads(args.axes.read_text(encoding="utf-8")) if args.axes else None
        try:
            jobs = report.figure_jobs(data, axes=axes)
        except ValueError as e:
            parser.error(f"--axes: {e}")
        for name in set(axes or {}) - {job.name for job in jobs}:
            print(f"  --axes: no figure called {name}")
        figures = report.render_all(jobs, formats, args.workers)
        out = args.out / project
        out.mkdir(parents=True, exist_ok=True)
        for name, files in figures.items():
            for fmt, content in files.items():
                (out / f"{name}.{fmt}").write_bytes(content)
        tables = [(spec.title, df) for spec, df in report.tables(data, raw)]
        (out / "tables.xlsx").write_bytes(to_xlsx(tables, stats.NOTE))
        print(f"Wrote {len(figures)} figures and {len(tables)} tables (tables.xlsx) to {out}")


def _print_check(check: dict[str, dict]) -> None:
    """What didn't read cleanly from an export workbook (see AgsWorkbook.check)."""
    print(f"Read {sum(c['rows'] for c in check.values())} rows in {len(check)} AGS groups")
    for group, notes in AgsWorkbook.remarks(check):
        print(f"  {group}: {'; '.join(notes)}")


if __name__ == "__main__":
    main()
