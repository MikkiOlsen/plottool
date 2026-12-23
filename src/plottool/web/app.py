"""Web front end: FastAPI + Jinja templates + htmx.

    uv run plottool serve        -> http://127.0.0.1:8000

Data comes from an uploaded AGS export workbook (the .xlsx the conversion tool makes, which the
legacy tool imports) or, when PLOTTOOL_DB is set, from the database. Until the tool runs on the
server, the uploaded file is the main way in. POST /upload keeps the file in a temp folder under a
source id; every later request names it with the form field `source` ("" = the database).

How a run works:
  1. POST /run queries the database, does the calculations and filtering, builds the
     tables and stores the figure jobs under a run id. It returns HTML with one <img>
     per figure and the tables, right away.
  2. The browser then requests each /fig/<run>/<name>.svg (?lang=da: in Danish, the switch in the
     top bar). Each figure is drawn in a worker process when first asked for, and cached for the run.
So figures appear one by one as they finish, with no WebSocket needed.
"""

import asyncio
import io
import json
import math
import os
import shutil
import tempfile
import time
import uuid
import zipfile
from collections import OrderedDict
from concurrent.futures import ProcessPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .. import __version__, report
from ..data import queries
from ..data.db import connection
from ..data.xlsx import AgsWorkbook
from ..figures import catalog
from ..figures.excel import chart_format
from ..figures.language import Lang
from ..figures.style import dk_number
from ..figures.styles import SOIL_TYPES, soil_types
from ..tables import stats
from ..tables.export import to_xlsx

HERE = Path(__file__).parent
DB_URL = os.environ.get("PLOTTOOL_DB") or None  # None: uploaded files only (until the server)
WORKERS = int(os.environ.get("PLOTTOOL_WORKERS", "2"))
MAX_RUNS = 10  # finished runs kept in memory; the oldest is dropped first
MAX_SOURCES = 10  # uploaded files kept; the oldest is deleted first
MAX_UPLOAD_MB = 50
MEDIA_TYPES = {"svg": "image/svg+xml", "png": "image/png", "pdf": "application/pdf"}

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

# run id -> {"project", "jobs": {name: FigureJob}, "cache": {(name, fmt, lang): Future of report.render},
#            "versions": {name: number of axis changes}, "tables": [(title, df)]}
runs: OrderedDict[str, dict] = OrderedDict()
# source id -> {"path", "filename", "check"}. Uploads are project data: they only live in a temp
# folder, which is deleted when the source is dropped or the app stops.
sources: OrderedDict[str, dict] = OrderedDict()
pool: ProcessPoolExecutor | None = None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global pool
    # max_tasks_per_child restarts a worker now and then, so memory can't creep up over time.
    pool = report.process_pool(WORKERS, max_tasks_per_child=50)
    yield
    pool.shutdown(cancel_futures=True)
    while sources:
        _drop_source(next(iter(sources)))


app = FastAPI(lifespan=lifespan)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")


def _sections(items, sections):
    return [(s, [i for i in items if i.section == s]) for s in sections]


def _drop_source(source_id: str) -> None:
    shutil.rmtree(Path(sources.pop(source_id)["path"]).parent, ignore_errors=True)


def _connection(source: str):
    """The database for source "", otherwise the uploaded file with that id."""
    if not source:
        if DB_URL is None:
            raise HTTPException(404, "No database is set up. Upload an export file.")
        return connection(DB_URL)
    if source not in sources:
        raise HTTPException(404, "The uploaded file has expired. Upload it again.")
    sources.move_to_end(source)
    return connection(f"xlsx:///{sources[source]['path']}")


def _source_context(source: str) -> dict:
    with _connection(source) as conn:
        projects = queries.projects(conn).to_dicts()
    info = sources.get(source, {})
    return {
        "source": source,
        "projects": projects,
        "filename": info.get("filename"),
        "check": info.get("check"),
        "db": DB_URL is not None,
    }


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            **(_source_context("") if DB_URL else {"source": None, "db": False}),
            "figure_sections": _sections(catalog.FIGURES, catalog.SECTIONS),
            "table_sections": _sections(stats.TABLES, stats.SECTIONS),
            "db_url": DB_URL,
            "max_upload_mb": MAX_UPLOAD_MB,
            "version": __version__,
        },
    )


@app.get("/source", response_class=HTMLResponse)
def database_source(request: Request):
    """Back to the database after an upload."""
    return templates.TemplateResponse(request, "_source.html", _source_context(""))


@app.post("/upload", response_class=HTMLResponse)
def upload(request: Request, file: UploadFile = File()):
    """Keep an uploaded export workbook as a new source, check it, and show its projects."""

    def error(message: str):
        return templates.TemplateResponse(request, "_source.html", {"error": message, "db": DB_URL is not None})

    filename = Path(file.filename or "").name
    if not filename.lower().endswith(".xlsx"):
        return error("Choose an .xlsx file: the export from the conversion tool.")
    folder = Path(tempfile.mkdtemp(prefix="plottool-"))
    path = folder / "export.xlsx"
    with path.open("wb") as out:
        shutil.copyfileobj(file.file, out)
    if path.stat().st_size > MAX_UPLOAD_MB * 1024 * 1024:
        shutil.rmtree(folder, ignore_errors=True)
        return error(f"The file is larger than {MAX_UPLOAD_MB} MB.")
    try:
        workbook = AgsWorkbook(path)
        if "LOCA" not in workbook.sheets:
            raise ValueError("no LOCA sheet")
        check = workbook.check(queries.GROUPS)
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        return error(f"{filename} isn't an AGS export workbook (no LOCA sheet, or it can't be read).")

    source = uuid.uuid4().hex
    sources[source] = {
        "path": str(path),
        "filename": filename,
        "check": {
            "groups": len(check),
            "rows": sum(c["rows"] for c in check.values()),
            "problems": AgsWorkbook.remarks(check),
        },
    }
    while len(sources) > MAX_SOURCES:
        _drop_source(next(iter(sources)))
    return templates.TemplateResponse(request, "_source.html", _source_context(source))


@app.get("/filters", response_class=HTMLResponse)
def filters(request: Request, project: str, source: str = ""):
    with _connection(source) as conn:
        locs = queries.group(conn, "LOCA", project).to_dicts()
        geology = queries.geology_codes(conn, project)
        weathering = queries.weathering_classes(conn, project)
    geology = {code: soil_types(code) for code in geology}
    offered = [(t, label) for t, (label, _) in SOIL_TYPES.items() if any(t in ts for ts in geology.values())]
    return templates.TemplateResponse(
        request,
        "_filters.html",
        {"locations": locs, "geology": geology, "soil_types": offered, "weathering": weathering},
    )


@app.post("/run", response_class=HTMLResponse)
def run(
    request: Request,
    project: str = Form(default=""),
    source: str = Form(default=""),
    locations: list[str] = Form(default=[]),
    geology: list[str] = Form(default=[]),
    weathering: list[str] = Form(default=[]),
    figures: list[str] = Form(default=[]),
    tables: list[str] = Form(default=[]),
    background: bool = Form(default=False),
    ranges: bool = Form(default=False),
    axes: str = Form(default=""),  # JSON: the user's own axis settings per figure name (app.js keeps them)
    lang: Lang = Form(default="en"),  # the language of the figures (the switch in the top bar)
):
    def message(text: str):
        return templates.TemplateResponse(request, "_message.html", {"message": text})

    if not project:
        return message("Upload an export file first.")
    if source and source not in sources:
        return message("The uploaded file has expired. Upload it again.")
    if not locations or not (figures or tables):
        return message("Select at least one point and at least one figure or table.")
    t = time.perf_counter()
    with _connection(source) as conn:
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
    jobs = report.figure_jobs(filtered, figures, background=data if background else None, ranges=ranges)
    saved = _saved_axes(axes)
    for job in jobs:
        try:
            report.set_axes(job, saved.get(job.name))
        except ValueError:
            pass  # saved for an older version of the figure: its legacy axes
    table_results = report.tables(filtered, raw, tables, locations, geo_filter)
    calc_s = time.perf_counter() - t

    run_id = uuid.uuid4().hex
    runs[run_id] = {
        "project": project,
        "jobs": {job.name: job for job in jobs},
        "cache": {},
        "versions": {},
        "tables": [(spec.title, df) for spec, df in table_results],
    }
    while len(runs) > MAX_RUNS:
        runs.popitem(last=False)

    # figures asked for that have nothing to show with this data and these filters
    no_data = [
        spec.title
        for spec in catalog.FIGURES
        if spec.id in figures and not any(job.spec_id == spec.id and job.df.height for job in jobs)
    ]
    return templates.TemplateResponse(
        request,
        "_results.html",
        {
            "run_id": run_id,
            "lang": lang,
            "project": project,
            "project_name": names.get(project),
            "filename": sources[source]["filename"] if source else None,
            "no_data": no_data,
            # one catalog entry can give several figures (e.g. one per geology unit)
            "figure_sections": [
                (s, [_card(run_id, runs[run_id], job) for f in specs for job in jobs if job.spec_id == f.id])
                for s, specs in _sections(catalog.FIGURES, catalog.SECTIONS)
            ],
            "n_figures": len(jobs),
            "tables": [(spec, df.columns, df.rows()) for spec, df in table_results],
            "note": stats.NOTE,
            "rows": sum(df.height for df in filtered.values()),
            "query_s": query_s,
            "calc_s": calc_s,
        },
    )


def _get_run(run_id: str) -> dict:
    run = runs.get(run_id)
    if run is None:
        raise HTTPException(404, "This run has expired. Press 'Generate' again.")
    return run


# ---------------------------------------------------------------- the user's own axes


def _saved_axes(text: str) -> dict:
    """The axis settings the browser kept ({figure name: settings}); anything unreadable is ignored."""
    try:
        saved = json.loads(text) if text else {}
    except ValueError:
        return {}
    return saved if isinstance(saved, dict) else {}


def _number(text: str) -> float:
    """A number as typed or as shown (style.dk_number), with a decimal comma or point (1.234,5 / 1234.5)
    and a hyphen or minus sign."""
    text = text.replace("−", "-")
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    try:
        return float(text)
    except ValueError:
        raise ValueError(f"{text!r} is not a number") from None


def _axis_form_settings(form, legacy_fmt: dict) -> dict:
    """The settings from a figure's axes form (figures.excel.with_axes): an empty limit keeps the legacy
    one, an emptied title field removes the title, and the log box and titles only count where they
    differ from the legacy chart; the legend only counts when it is switched off."""
    out = {}
    title = _typed_title(form, "title", legacy_fmt)
    if title is not None:
        out["title"] = title
    if form.get("legend") is None:
        out["legend"] = False
    for key in ("x_axis", "y_axis"):
        settings = {}
        title = _typed_title(form, f"{key}_title", legacy_fmt[key])
        if title is not None:
            settings["title"] = title
        for field in ("min", "max", "step"):
            text = str(form.get(f"{key}_{field}") or "").strip()
            if text:
                settings[field] = "auto" if text.lower() == "auto" else _number(text)
        log = form.get(f"{key}_log") is not None
        if log != bool(legacy_fmt[key].get("log")):
            settings["log"] = log
        if settings:
            out[key] = settings
    return out


def _legacy_title(fmt: dict) -> str:
    return (fmt.get("title") or {}).get("text") or ""


def _typed_title(form, name: str, legacy_fmt: dict) -> str | None:
    """The title as typed ("": none), or None where the field is missing or still has the legacy text."""
    if name not in form:
        return None
    text = str(form.get(name)).strip()
    return None if text == _legacy_title(legacy_fmt) else text


def _shown(value) -> str:
    return "" if value is None else value if isinstance(value, str) else dk_number(value)


def _card(run_id: str, run: dict, job: report.FigureJob, error: str | None = None, typed=None) -> dict:
    """What templates/_figure.html shows for one figure: the image, and the axes form if it has one
    (with the values as typed, if they gave an error)."""
    axes = []
    title = None
    settings = job.kwargs.get("axes") or {}
    legend = typed.get("legend") is not None if typed is not None else settings.get("legend", True)
    if catalog.BY_ID[job.spec_id].type.adjustable_axes:
        fmt = chart_format(job.kwargs["legacy"])
        title = {"value": typed.get("title", "") if typed is not None else settings.get("title", _legacy_title(fmt))}
        for key in ("x_axis", "y_axis"):
            legacy, mine = fmt[key], settings.get(key, {})
            row = {
                "min": _shown(mine.get("min")),
                "max": _shown(mine.get("max")),
                "step": _shown(mine.get("step")),
                "log": mine.get("log", bool(legacy.get("log"))),
                "title": mine.get("title", _legacy_title(legacy)),
            }
            if typed is not None:
                row = {
                    "min": typed.get(f"{key}_min", ""),
                    "max": typed.get(f"{key}_max", ""),
                    "step": typed.get(f"{key}_step", ""),
                    "log": typed.get(f"{key}_log") is not None,
                    "title": typed.get(f"{key}_title", ""),
                }
            axes.append(
                {
                    **row,
                    "key": key,
                    "label": _legacy_title(legacy) or f"{key[0]} axis",
                    "legacy_min": _shown(legacy.get("min")) or "auto",
                    "legacy_max": _shown(legacy.get("max")) or "auto",
                    "legacy_step": _shown(legacy.get("major_unit")) or "auto",
                }
            )
    return {
        "run_id": run_id,
        "project": run["project"],
        "job": job,
        "version": run["versions"].get(job.name, 0),
        "title": title,
        "legend": legend,
        "axes": axes,
        "settings": json.dumps(settings),
        "error": error,
    }


@app.post("/axes/{run_id}/{name}", response_class=HTMLResponse)
async def set_axes(request: Request, run_id: str, name: str):
    """Draw one figure again with the axes from its form ("reset": the legacy axes again)."""
    run = _get_run(run_id)
    job = run["jobs"].get(name)
    if job is None:
        raise HTTPException(404)
    form = await request.form()
    lang = "da" if form.get("lang") == "da" else "en"
    error = typed = None
    try:
        report.set_axes(job, {} if form.get("reset") else _axis_form_settings(form, chart_format(job.kwargs["legacy"])))
    except ValueError as e:
        error, typed = str(e), form
    else:
        for key in [key for key in run["cache"] if key[0] == name]:
            del run["cache"][key]
        run["versions"][name] = run["versions"].get(name, 0) + 1  # a new image URL, so the browser fetches it
    return templates.TemplateResponse(
        request, "_figure.html", {"card": _card(run_id, run, job, error, typed), "lang": lang}
    )


async def _render(run_id: str, name: str, fmts: tuple[str, ...], lang: Lang) -> dict[str, bytes]:
    """The figure in each format, with its texts in `lang`. The formats not yet asked for are drawn in
    one worker call (the figure is built once), and a render in progress is shared by everyone who asks
    for it."""
    run = _get_run(run_id)
    job = run["jobs"].get(name)
    if job is None or not all(fmt in MEDIA_TYPES for fmt in fmts):
        raise HTTPException(404)
    cache = run["cache"]
    missing = tuple(fmt for fmt in fmts if (name, fmt, lang) not in cache)
    if missing:
        future = asyncio.get_running_loop().run_in_executor(pool, report.render, job, missing, lang)
        for fmt in missing:
            cache[(name, fmt, lang)] = future
    try:
        return {fmt: (await cache[(name, fmt, lang)])[1][fmt] for fmt in fmts}
    except Exception:
        for fmt in fmts:  # a failed render isn't kept, so asking again tries again
            f = cache.get((name, fmt, lang))
            if f is not None and f.done() and (f.cancelled() or f.exception() is not None):
                del cache[(name, fmt, lang)]
        raise


@app.get("/fig/{run_id}/{name}.{fmt}")
async def figure(run_id: str, name: str, fmt: str, download: bool = False, lang: Lang = "en"):
    content = (await _render(run_id, name, (fmt,), lang))[fmt]
    headers = {"Content-Disposition": f'attachment; filename="{name}.{fmt}"'} if download else {}
    return Response(content, media_type=MEDIA_TYPES[fmt], headers=headers)


def _attachment(content: bytes, media_type: str, filename: str) -> Response:
    return Response(
        content, media_type=media_type, headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@app.get("/tables/{run_id}.xlsx")
def tables_xlsx(run_id: str):
    run = _get_run(run_id)
    return _attachment(
        to_xlsx(run["tables"], stats.NOTE),
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        f"{run['project']}_tables.xlsx",
    )


@app.get("/download/{run_id}.zip")
async def download(run_id: str, lang: Lang = "en"):
    run = _get_run(run_id)
    fmts = ("svg", "png", "pdf")
    contents = await asyncio.gather(*(_render(run_id, name, fmts, lang) for name in run["jobs"]))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for fmt in fmts:
            for name, files in zip(run["jobs"], contents):
                zf.writestr(f"{fmt}/{name}.{fmt}", files[fmt])
        if run["tables"]:
            zf.writestr("tables.xlsx", to_xlsx(run["tables"], stats.NOTE))
    return _attachment(buf.getvalue(), "application/zip", f"{run['project']}_figures.zip")
