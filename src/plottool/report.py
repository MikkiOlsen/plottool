"""One report run, split into the stages the benchmark times separately:

    load (database) -> calculate -> filter -> figure jobs -> render
                                           -> tables
"""

from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from typing import Callable

import polars as pl

from .calc import datasets as ds
from .data import queries
from .export import to_bytes
from .figures import catalog, scatter, special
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


# legacy charts drawn from the data sheets (the others are pivot charts on the Data Model)
SHEET_CHARTS = ("scatter", "plasticity", "grain_size")

MAKERS = {
    "scatter": scatter.category_scatter,
    "plasticity": scatter.category_scatter,
    "grain_size": special.grain_size,
    "class_distribution": special.class_distribution,
    "class_vs_level": special.class_vs_level,
}


def _columns(spec: catalog.FigureSpec) -> list[str] | None:
    """Only send the columns a figure needs to the worker process."""
    p = spec.params
    if spec.kind in ("scatter", "plasticity"):
        return list(dict.fromkeys([p["x"], p["y"], p["category"]]))
    if spec.kind == "grain_size":
        return ["LEGEND", "GEOL_LEG_C", "GRAT_SIZE", "GRAT_PERP"]
    return ["GEOL_LEG_C", "Level", "Layer_Thickness", p["cls"]]


def figure_jobs(filtered: dict[str, pl.DataFrame], figure_ids=None,
                background: dict[str, pl.DataFrame] | None = None, legacy_filter: bool = True) -> list[FigureJob]:
    """figure_ids: ids from figures.catalog (None = all). background: unfiltered datasets
    to show as a grey point cloud behind scatter plots (the legacy 'Show background data').
    legacy_filter: the charts drawn from data sheets leave out geology / weathering NA, as the
    legacy charts do after "Apply filter" (datasets.legacy_chart_rows); False only to compare with
    legacy runs made without it (tools/legacy_compare.py)."""
    wanted = set(figure_ids) if figure_ids is not None else None
    jobs = []
    for spec in catalog.FIGURES:
        if wanted is not None and spec.id not in wanted:
            continue
        cols = _columns(spec)
        df = filtered[spec.dataset]
        if legacy_filter and spec.kind in SHEET_CHARTS:
            df = ds.legacy_chart_rows(spec.dataset, df)
        df = df.select(cols)
        kwargs = dict(spec.params, title=spec.title, legacy=spec.legacy)
        if background is not None and spec.kind == "scatter":
            kwargs["background"] = background[spec.dataset].select(spec.params["x"], spec.params["y"])
        if kwargs.pop("by_geology", False):  # legacy Chart 5 / 15: one chart per geology unit
            for unit in special.units_in(df):
                jobs.append(FigureJob(f"{spec.id}_{unit}", f"{spec.title}: {unit}", MAKERS[spec.kind], df,
                                      dict(kwargs, unit=unit), spec.id))
            continue
        jobs.append(FigureJob(spec.id, spec.title, MAKERS[spec.kind], df, kwargs, spec.id))
    return jobs


def tables(filtered, raw, table_ids=None, locations=None, geology=None) -> list[tuple[stats.TableSpec, pl.DataFrame]]:
    wanted = set(table_ids) if table_ids is not None else None
    return [(spec, stats.build_table(spec, filtered, raw, locations, geology))
            for spec in stats.TABLES if wanted is None or spec.id in wanted]


def render(job: FigureJob, formats=("svg", "png")) -> tuple[str, dict[str, bytes]]:
    fig = job.make(job.df, **job.kwargs)
    return job.name, {fmt: to_bytes(fig, fmt) for fmt in formats}


def render_all(jobs: list[FigureJob], formats=("svg", "png"), workers: int = 1) -> dict[str, dict[str, bytes]]:
    """Render all figures, in this process (workers=1) or in a pool of worker processes."""
    if workers <= 1:
        return dict(render(job, formats) for job in jobs)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return dict(pool.map(render, jobs, [formats] * len(jobs)))
