"""One report run, split into the stages the benchmark times separately:

load (database) -> calculate -> filter -> figure jobs -> render
                                       -> tables
"""

import multiprocessing
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field

import polars as pl

from .calc import datasets as ds
from .data import queries
from .export import to_bytes
from .figures import catalog, excel, special
from .figures.language import Lang
from .tables import stats


def load(conn, project: str) -> dict[str, pl.DataFrame]:
    """All AGS groups the tool uses, for the whole project."""
    return queries.all_groups(conn, project)


def calculate(raw: dict[str, pl.DataFrame]) -> dict[str, pl.DataFrame]:
    return ds.build(raw)


def apply_filters(data, locations=None, geology=None, weathering=None):
    return ds.apply_filters(data, locations, geology, weathering)


@dataclass
class FigureJob:
    """Everything needed to draw one figure. Plain data, so it can be sent to another process."""

    name: str
    title: str
    make: Callable  # a module-level figure function
    df: pl.DataFrame
    kwargs: dict = field(default_factory=dict)
    spec_id: str = ""  # the catalog entry (one entry can give several figures, e.g. one per geology unit)


def figure_jobs(
    filtered: dict[str, pl.DataFrame],
    figure_ids=None,
    background: dict[str, pl.DataFrame] | None = None,
    legacy_filter: bool = True,
    axes: dict[str, dict] | None = None,
    ranges: bool = False,
) -> list[FigureJob]:
    """figure_ids: ids from figures.catalog (None = all). background: unfiltered datasets
    to show as a grey point cloud behind scatter plots (the legacy 'Show background data').
    ranges: grain size curves as one grey band per geology code (special.grain_size).
    axes: the user's own axis settings per figure name (set_axes); names not drawn are ignored.
    legacy_filter: the charts drawn from data sheets leave out geology / weathering NA, as the
    legacy charts do after "Apply filter" (datasets.legacy_chart_rows); False only to compare with
    legacy runs made without it (tools/legacy/legacy_compare.py)."""
    wanted = set(figure_ids) if figure_ids is not None else None
    jobs = []
    for spec in catalog.FIGURES:
        if wanted is not None and spec.id not in wanted:
            continue
        kind = spec.type
        df = filtered[spec.dataset]
        if legacy_filter and kind.from_sheet:
            df = ds.legacy_chart_rows(spec.dataset, df)
        df = df.select(kind.columns(spec.params))  # only what the figure needs goes to the worker process
        kwargs = dict(spec.params, legacy=spec.legacy)
        if background is not None and kind.background:
            kwargs["background"] = background[spec.dataset].select(spec.params["x"], spec.params["y"])
        if ranges and kind.ranges:
            kwargs["ranges"] = True
        if kwargs.pop("by_geology", False):  # legacy Chart 5 / 15: one chart per geology unit
            jobs.extend(
                FigureJob(f"{spec.id}_{unit}", f"{spec.title}: {unit}", kind.draw, df, dict(kwargs, unit=unit), spec.id)
                for unit in special.units_in(df)
            )
            continue
        jobs.append(FigureJob(spec.id, spec.title, kind.draw, df, kwargs, spec.id))
    for job in jobs:
        try:
            set_axes(job, (axes or {}).get(job.name))
        except ValueError as e:
            raise ValueError(f"{job.name}: {e}") from None
    return jobs


def set_axes(job: FigureJob, axes: dict | None) -> None:
    """Draw the figure with the user's own axis settings (figures.excel.with_axes); None or {}: the
    legacy axes again. Raises ValueError, before anything is drawn, if the figure's axes can't be set
    or the settings can't be drawn."""
    if not axes:
        job.kwargs.pop("axes", None)
        return
    if not catalog.BY_ID[job.spec_id].type.adjustable_axes:
        raise ValueError("the axes of this figure can't be set")
    excel.with_axes(excel.chart_format(job.kwargs["legacy"]), axes)
    job.kwargs["axes"] = axes


def tables(filtered, raw, table_ids=None, locations=None, geology=None) -> list[tuple[stats.TableSpec, pl.DataFrame]]:
    wanted = set(table_ids) if table_ids is not None else None
    return [
        (spec, stats.build_table(spec, filtered, raw, locations, geology))
        for spec in stats.TABLES
        if wanted is None or spec.id in wanted
    ]


def render(job: FigureJob, formats=("svg", "png"), lang: Lang = "en") -> tuple[str, dict[str, bytes]]:
    fig = job.make(job.df, **job.kwargs, lang=lang)
    return job.name, {fmt: to_bytes(fig, fmt) for fmt in formats}


def process_pool(workers: int, **kwargs) -> ProcessPoolExecutor:
    """Worker processes for drawing figures, started fresh ("spawn") on every platform: forking a
    process that already runs Polars threads can hang (Linux), and Windows always spawns."""
    return ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn"), **kwargs)


def render_all(jobs: list[FigureJob], formats=("svg", "png"), workers: int = 1) -> dict[str, dict[str, bytes]]:
    """Render all figures, in this process (workers=1) or in a pool of worker processes."""
    if workers <= 1:
        return dict(render(job, formats) for job in jobs)
    with process_pool(workers) as pool:
        return dict(pool.map(render, jobs, [formats] * len(jobs)))
