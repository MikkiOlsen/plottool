"""Mutation testing of the calculations and tables with cosmic-ray, resumable at any time.

    uv run python tools/mutation.py init [--workers 4]   # once: copy the code, list the mutants, baseline
    uv run python tools/mutation.py run                  # run / resume; stop with Ctrl+C or shut down any time
    uv run python tools/mutation.py report               # summary + out/mutation/report.html

cosmic-ray writes each mutant into the source file on disk, so it never touches this repo: it works
in copies (out/mutation/work-1, work-2, ...), one per worker, each with its own .venv. `run` first
restores every copy from out/mutation/pristine (a shutdown can leave a mutant in a file) and puts
mutants that were cut off back in the queue, then lets cosmic-ray do what is left. Results are in
out/mutation/session.sqlite.

The tests run with the "mutation" hypothesis profile (tests/conftest.py): 15 examples per property,
the same ones each time. If the code changes after `init`, start again with `init --fresh`.
"""

import argparse
import filecmp
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out" / "mutation"
PRISTINE = OUT / "pristine"
SESSION = OUT / "session.sqlite"
CONFIG = OUT / "cosmic-ray.toml"
COPY = ["src", "tests", "pyproject.toml", "uv.lock", ".python-version", "README.md"]
MODULES = ["src/plottool/calc/datasets.py", "src/plottool/tables/stats.py"]
# fastest first; -x stops at the first failure, so most mutants are killed in seconds
TESTS = ["tests/test_styles.py", "tests/test_db.py", "tests/test_calc_and_figures.py", "tests/test_legacy_rules.py"]
TIMEOUT = 600  # s per mutant (a mutant can make a loop endless); the whole suite takes ~80 s
FIRST_PORT = 9876
# VIRTUAL_ENV dropped: each copy runs in its own .venv, not this repo's
ENV = {
    **{k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"},
    "HYPOTHESIS_PROFILE": "mutation",
    "PYTHONIOENCODING": "utf-8",
}


def kill_leftovers() -> None:
    """Workers and tests left running by a run that was killed (not shut down) still hold the copies."""
    import psutil

    def ours(info) -> bool:
        in_out = info["cwd"] and Path(info["cwd"]).resolve().is_relative_to(OUT)
        return bool(in_out or any(str(OUT) in arg for arg in info["cmdline"] or []))

    me = {os.getpid(), *(p.pid for p in psutil.Process().parents())}
    found = [p for p in psutil.process_iter(["cwd", "cmdline"]) if p.pid not in me and ours(p.info)]
    for p in list(found):
        try:
            found += p.children(recursive=True)
        except psutil.Error:
            pass
    for p in found:  # one at a time: a process that is already gone mustn't stop the others
        try:
            p.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(found, timeout=15)  # Windows releases their files only once they are gone


def work_dir(i: int) -> Path:
    return OUT / f"work-{i}"


def workers() -> int:
    return len(list(OUT.glob("work-*")))


def copy_code(dest: Path) -> None:
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache", ".hypothesis")
    for name in COPY:
        src, dst = ROOT / name, dest / name
        if dst.is_dir():
            shutil.rmtree(dst)
        if src.is_dir():
            shutil.copytree(src, dst, ignore=ignore)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)


def restore(dest: Path) -> None:
    """Put the unmutated source back (a run cut off mid-mutant leaves the mutant in the file). Mutants
    only change files, so copying over them is enough; deleting the tree first fails on Windows while
    a virus scanner or the indexer still has a file open."""
    for attempt in range(30):
        try:
            shutil.copytree(PRISTINE / "src", dest / "src", dirs_exist_ok=True)
            return
        except shutil.Error:  # a file still in use by a process that is just exiting
            if attempt == 29:
                raise
            time.sleep(2)


def cosmic_ray(*args, cwd: Path = OUT, **kwargs) -> subprocess.CompletedProcess:
    """cosmic-ray from the .venv of work-1 (so it imports the copy, not this repo)."""
    return subprocess.run(["uv", "run", "--project", str(work_dir(1)), *args], cwd=cwd, env=ENV, **kwargs)


# through uv: on Windows a bare "python" started by cosmic-ray finds the base interpreter (the venv's
# python.exe is only a launcher), which has no pytest, and every mutant would count as killed
TEST_COMMAND = [
    "uv",
    "run",
    "--no-sync",
    "--project",
    ".",
    "python",
    "-m",
    "pytest",
    "-x",
    "-q",
    "-p",
    "no:cacheprovider",
    *TESTS,
]


def write_config(n_workers: int) -> None:
    lines = [
        "[cosmic-ray]",
        f"module-path = {MODULES!r}",
        f"timeout = {TIMEOUT}.0",
        "excluded-modules = []",
        f"test-command = {' '.join(TEST_COMMAND)!r}",
        "",
        "[cosmic-ray.distributor]",
    ]
    if n_workers == 1:
        lines.append('name = "local"')
    else:
        urls = [f"http://localhost:{FIRST_PORT + i}" for i in range(n_workers)]
        lines += ['name = "http"', "", "[cosmic-ray.distributor.http]", f"worker-urls = {urls!r}"]
    CONFIG.write_text("\n".join(lines).replace("'", '"') + "\n", encoding="utf-8")


def code_changed() -> list[str]:
    """Files of this repo that differ from the copy the session was made from."""
    changed = []
    for name in COPY:
        a, b = ROOT / name, PRISTINE / name
        if a.is_file():
            if not filecmp.cmp(a, b, shallow=False):
                changed.append(name)
            continue
        for f in a.rglob("*.py"):
            g = b / f.relative_to(a)
            if not g.exists() or not filecmp.cmp(f, g, shallow=False):
                changed.append(str(f.relative_to(ROOT)))
    return changed


def init(args) -> None:
    if SESSION.exists() and not args.fresh:
        sys.exit(f"{SESSION} exists: `run` resumes it; `init --fresh` throws it away and starts again")
    kill_leftovers()
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    copy_code(PRISTINE)
    for i in range(1, args.workers + 1):
        copy_code(work_dir(i))
        print(f"setting up {work_dir(i).name} ...", flush=True)
        subprocess.run(["uv", "sync", "--project", str(work_dir(i)), "--quiet"], check=True, env=ENV)
    write_config(args.workers)
    cosmic_ray("cosmic-ray", "init", str(CONFIG), str(SESSION), cwd=work_dir(1), check=True)
    n = sqlite3.connect(SESSION).execute("select count(*) from work_items").fetchone()[0]
    print(f"{n} mutants in {', '.join(MODULES)}")
    # Not `cosmic-ray baseline`, which also "passes" when the tests never ran: the test command, run
    # the way cosmic-ray runs it for each mutant, must pass on the unmutated code.
    print("baseline: the tests must pass on the unmutated code ...", flush=True)
    t = time.perf_counter()
    check = (
        "from cosmic_ray.testing import run_tests; from cosmic_ray.work_item import TestOutcome; "
        f"outcome, output = run_tests({' '.join(TEST_COMMAND)!r}, {TIMEOUT}); print(output[-3000:]); "
        "raise SystemExit(outcome != TestOutcome.SURVIVED)"
    )
    if cosmic_ray("python", "-c", check, cwd=work_dir(1)).returncode:
        sys.exit("baseline FAILED: the tests don't pass without any mutation (output above)")
    s = time.perf_counter() - t
    print(
        f"baseline passed in {s:.0f} s. At most {n * s / args.workers / 3600:.0f} h with {args.workers} "
        f"worker(s) (killed mutants stop at the first failing test, so less). Now: tools/mutation.py run"
    )


def pending() -> int:
    with sqlite3.connect(SESSION) as db:
        return db.execute(
            "select count(*) from work_items where job_id not in (select job_id from work_results)"
        ).fetchone()[0]


def wait_for_port(port: int, seconds: float = 120) -> None:
    deadline = time.time() + seconds
    while time.time() < deadline:
        with socket.socket() as s:
            if s.connect_ex(("localhost", port)) == 0:
                return
        time.sleep(1)
    raise TimeoutError(f"worker on port {port} did not start")


def run(_args) -> None:
    if not SESSION.exists():
        sys.exit("no session yet: run `tools/mutation.py init` first")
    if changed := code_changed():
        print(
            f"NOTE: the code changed since `init` ({', '.join(changed[:5])}); these results are for the "
            "old code. `init --fresh` starts again on the current code."
        )
    db = sqlite3.connect(SESSION)
    # cut off (worker gone, shutdown during a request): not a result, so do it again
    retried = db.execute("delete from work_results where worker_outcome = 'ABNORMAL'").rowcount
    db.commit()
    done, total = (
        db.execute(q).fetchone()[0] for q in ("select count(*) from work_results", "select count(*) from work_items")
    )
    db.close()
    print(f"{done} of {total} mutants done" + (f" ({retried} cut off earlier, done again)" if retried else ""))
    kill_leftovers()
    n = workers()
    servers = []
    try:
        for i in range(1, n + 1):
            restore(work_dir(i))
        if n > 1:
            for i in range(n):
                # stays open while the worker runs in the background (closed when the process ends)
                log = open(OUT / f"worker-{i + 1}.log", "a", encoding="utf-8")  # noqa: SIM115
                servers.append(
                    subprocess.Popen(
                        [
                            "uv",
                            "run",
                            "--project",
                            str(work_dir(i + 1)),
                            "cosmic-ray",
                            "http-worker",
                            "--port",
                            str(FIRST_PORT + i),
                        ],
                        cwd=work_dir(i + 1),
                        env=ENV,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                    )
                )
            for i in range(n):
                wait_for_port(FIRST_PORT + i)
        print(f"running with {n} worker(s); stop any time with Ctrl+C, `run` again to resume", flush=True)
        # cosmic-ray's exec can stop with work left (it reads the pending list through a database query
        # while results are written to the same database), so start it again until nothing is left
        while (left := pending()) and (
            result := cosmic_ray("cosmic-ray", "exec", str(CONFIG), str(SESSION), cwd=work_dir(1))
        ):
            if pending() == left:
                sys.exit(f"cosmic-ray exec made no progress (exit code {result.returncode}); see output above")
    except KeyboardInterrupt:
        print("\nstopped; `tools/mutation.py run` resumes")
    finally:
        for p in servers:
            p.terminate()
        for p in servers:
            p.wait()
        for i in range(1, n + 1):
            restore(work_dir(i))
    report(None, brief=True)


def report(_args, brief: bool = False) -> None:
    if not SESSION.exists():
        sys.exit("no session yet: run `tools/mutation.py init` first")
    db = sqlite3.connect(SESSION)
    total = db.execute("select count(*) from work_items").fetchone()[0]
    rows = db.execute("select worker_outcome, test_outcome, count(*) from work_results group by 1, 2").fetchall()
    counts = {(w, t): c for w, t, c in rows}
    done = sum(counts.values())
    survived = counts.get(("NORMAL", "SURVIVED"), 0)
    killed = sum(c for (w, t), c in counts.items() if t == "KILLED")
    timeouts = sum(c for (w, _), c in counts.items() if w == "TIMEOUT")
    print(
        f"\n{done} of {total} mutants done: {killed} killed, {timeouts} timed out (counted as killed), "
        f"{survived} survived" + (f" = {100 * survived / done:.1f} % survived" if done else "")
    )
    if brief:
        return
    per_module = db.execute(
        "select m.module_path, count(*) from work_results r join mutation_specs m using (job_id) "
        "where r.test_outcome = 'SURVIVED' group by 1"
    ).fetchall()
    for module, c in per_module:
        print(f"  {c:4d} survived in {module}")
    html = OUT / "report.html"
    with open(html, "w", encoding="utf-8") as f:
        cosmic_ray("cr-html", "--only-completed", "--skip-success", str(SESSION), stdout=f, cwd=work_dir(1))
    print(f"surviving mutants with their diffs: {html}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("init", help="copy the code, list the mutants and run the baseline")
    p.add_argument("--workers", type=int, default=4, help="parallel copies (each ~0.5 GB memory)")
    p.add_argument("--fresh", action="store_true", help="throw away an existing session")
    p.set_defaults(fn=init)
    sub.add_parser("run", help="run / resume the remaining mutants").set_defaults(fn=run)
    sub.add_parser("report", help="summary and HTML report").set_defaults(fn=report)
    args = parser.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
