"""Web front end: FastAPI + Jinja templates + htmx.

    uv run plottool serve        -> http://127.0.0.1:8000

How a run works:
  1. POST /run queries the database, does the calculations and filtering, builds the
     tables and stores the figure jobs under a run id. It returns HTML with one <img>
     per figure and the tables, right away.
  2. The browser then requests each /fig/<run>/<name>.svg. Each figure is drawn
     in a worker process when first asked for, and cached for the run.
So figures appear one by one as they finish, with no WebSocket needed.
"""

import asyncio
import io
import math
import os
import time
import uuid
import zipfile
from collections import OrderedDict
from concurrent.futures import ProcessPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .. import __version__, report
from ..data import queries
from ..data.db import connection
from ..figures import catalog
from ..figures.style import dk_number
from ..tables import stats
from ..tables.export import to_xlsx

HERE = Path(__file__).parent
DB_URL = os.environ.get("PLOTTOOL_DB", "sqlite:///data/demo.sqlite")
WORKERS = int(os.environ.get("PLOTTOOL_WORKERS", "2"))
MAX_RUNS = 10  # finished runs kept in memory; the oldest is dropped first
MEDIA_TYPES = {"svg": "image/svg+xml", "png": "image/png", "pdf": "application/pdf"}
TABLE_NOTE = ("P5 / P40 / P95 = 5th / 40th / 95th percentile (the legacy 'Range, Min' / "
              "'Conservative Mean' / 'Range, Max'); St. Dev = sample standard deviation.")

templates = Jinja2Templates(directory=HERE / "templates")


def _dk(value, decimals=2):
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return value
    return dk_number(value, 0 if isinstance(value, int) else decimals)


def _static(name: str) -> str:
    """URL of a static file, with its modification time so browsers fetch it again after a change."""
    return f"/static/{name}?v={int((HERE / 'static' / name).stat().st_mtime)}"


templates.env.filters["dk"] = _dk
templates.env.globals["static"] = _static

# run id -> {"project", "jobs": {name: FigureJob}, "cache": {(name, fmt): Future of report.render},
#            "tables": [(title, df)]}
runs: OrderedDict[str, dict] = OrderedDict()
pool: ProcessPoolExecutor | None = None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global pool
    # max_tasks_per_child restarts a worker now and then, so memory can't creep up over time.
    pool = ProcessPoolExecutor(max_workers=WORKERS, max_tasks_per_child=50)
    yield
    pool.shutdown(cancel_futures=True)


app = FastAPI(lifespan=lifespan)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")


def _sections(items, sections):
    return [(s, [i for i in items if i.section == s]) for s in sections]


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    with connection(DB_URL) as conn:
        projects = queries.projects(conn).to_dicts()
    return templates.TemplateResponse(request, "index.html", {
        "projects": projects,
        "figure_sections": _sections(catalog.FIGURES, catalog.SECTIONS),
        "table_sections": _sections(stats.TABLES, stats.SECTIONS),
        "db_url": DB_URL,
        "version": __version__,
    })


@app.get("/filters", response_class=HTMLResponse)
def filters(request: Request, project: str):
    with connection(DB_URL) as conn:
        locs = queries.locations(conn, project).to_dicts()
        geology = queries.geology_codes(conn, project)
        weathering = queries.weathering_classes(conn, project)
    return templates.TemplateResponse(request, "_filters.html", {
        "locations": locs, "geology": geology, "weathering": weathering})


@app.post("/run", response_class=HTMLResponse)
def run(
    request: Request,
    project: str = Form(),
    locations: list[str] = Form(default=[]),
    geology: list[str] = Form(default=[]),
    weathering: list[str] = Form(default=[]),
    figures: list[str] = Form(default=[]),
    tables: list[str] = Form(default=[]),
    background: bool = Form(default=False),
):
    if not locations or not (figures or tables):
        return templates.TemplateResponse(request, "_message.html", {
            "message": "Select at least one location and at least one figure or table."})
    t = time.perf_counter()
    with connection(DB_URL) as conn:
        raw = report.load(conn, project)
        all_geology = queries.geology_codes(conn, project)
        all_weathering = queries.weathering_classes(conn, project)
        names = {p["PROJ_ID"]: p["PROJ_NAME"] for p in queries.projects(conn).to_dicts()}
    query_s = time.perf_counter() - t

    t = time.perf_counter()
    data = report.calculate(raw)
    # A filter with everything ticked is no filter (keeps rows with NA geology/weathering).
    geo_filter = None if set(geology) >= set(all_geology) else geology
    weth_filter = None if set(weathering) >= set(all_weathering) else weathering
    filtered = report.apply_filters(data, locations, geo_filter, weth_filter)
    jobs = report.figure_jobs(filtered, figures, background=data if background else None)
    table_results = report.tables(filtered, raw, tables, locations, geo_filter)
    calc_s = time.perf_counter() - t

    run_id = uuid.uuid4().hex
    runs[run_id] = {"project": project, "jobs": {job.name: job for job in jobs}, "cache": {},
                    "tables": [(spec.title, df) for spec, df in table_results]}
    while len(runs) > MAX_RUNS:
        runs.popitem(last=False)

    return templates.TemplateResponse(request, "_results.html", {
        "run_id": run_id,
        "project": project,
        "project_name": names.get(project),
        # one catalog entry can give several figures (e.g. one per geology unit)
        "figure_sections": [(s, [job for f in specs for job in jobs if job.spec_id == f.id])
                            for s, specs in _sections(catalog.FIGURES, catalog.SECTIONS)],
        "n_figures": len(jobs),
        "tables": [(spec, df.columns, df.rows()) for spec, df in table_results],
        "note": TABLE_NOTE,
        "rows": sum(df.height for df in filtered.values()),
        "query_s": query_s,
        "calc_s": calc_s,
    })


def _get_run(run_id: str) -> dict:
    run = runs.get(run_id)
    if run is None:
        raise HTTPException(404, "This run has expired. Press 'Make figures' again.")
    return run


async def _render(run_id: str, name: str, fmts: tuple[str, ...]) -> dict[str, bytes]:
    """The figure in each format. The formats not yet asked for are drawn in one worker call (the
    figure is built once), and a render in progress is shared by everyone who asks for it."""
    run = _get_run(run_id)
    job = run["jobs"].get(name)
    if job is None or not all(fmt in MEDIA_TYPES for fmt in fmts):
        raise HTTPException(404)
    cache = run["cache"]
    missing = tuple(fmt for fmt in fmts if (name, fmt) not in cache)
    if missing:
        future = asyncio.get_running_loop().run_in_executor(pool, report.render, job, missing)
        for fmt in missing:
            cache[(name, fmt)] = future
    try:
        return {fmt: (await cache[(name, fmt)])[1][fmt] for fmt in fmts}
    except Exception:
        for fmt in fmts:  # a failed render isn't kept, so asking again tries again
            f = cache.get((name, fmt))
            if f is not None and f.done() and (f.cancelled() or f.exception() is not None):
                del cache[(name, fmt)]
        raise


@app.get("/fig/{run_id}/{name}.{fmt}")
async def figure(run_id: str, name: str, fmt: str, download: bool = False):
    content = (await _render(run_id, name, (fmt,)))[fmt]
    headers = {"Content-Disposition": f'attachment; filename="{name}.{fmt}"'} if download else {}
    return Response(content, media_type=MEDIA_TYPES[fmt], headers=headers)


def _attachment(content: bytes, media_type: str, filename: str) -> Response:
    return Response(content, media_type=media_type,
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.get("/tables/{run_id}.xlsx")
def tables_xlsx(run_id: str):
    run = _get_run(run_id)
    return _attachment(to_xlsx(run["tables"], TABLE_NOTE),
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       f"{run['project']}_tables.xlsx")


@app.get("/download/{run_id}.zip")
async def download(run_id: str):
    run = _get_run(run_id)
    fmts = ("svg", "png", "pdf")
    contents = await asyncio.gather(*(_render(run_id, name, fmts) for name in run["jobs"]))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for fmt in fmts:
            for name, files in zip(run["jobs"], contents):
                zf.writestr(f"{fmt}/{name}.{fmt}", files[fmt])
        if run["tables"]:
            zf.writestr("tables.xlsx", to_xlsx(run["tables"], TABLE_NOTE))
    return _attachment(buf.getvalue(), "application/zip", f"{run['project']}_figures.zip")
