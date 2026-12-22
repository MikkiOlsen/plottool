"""Run the legacy Excel tool on many AGS exports at the same time, and compare each with this tool.

    uv run --with pywin32 python tools/legacy/legacy_batch.py LEGACY.xlsm data/hypothesis/*.xlsx --workers 6

Each export gets its own Excel process and workbook copy (tools/legacy/legacy_run.py, which also answers
the macros' error dialogs) and its own folder out/legacy-<name>/ with run.log, dialogs.json and
comparison.txt. A summary is printed and written to out/legacy-batch-summary.txt.
Each Excel instance needs about 1-1.5 GB of memory.

Resumable: stop it (or shut the computer down) any time and run the same command again. An export
whose legacy run finished (timings.json is written last) is not run in Excel again; one that was
cut off starts again from the beginning. The comparison is cheap, so it is always done again, with
the current code. --compare-only skips Excel altogether.
"""

import argparse
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENV = {**os.environ, "PYTHONIOENCODING": "utf-8"}


def out_dir(export: Path) -> Path:
    return Path("out") / f"legacy-{export.stem}"


def legacy_done(export: Path) -> bool:
    return (out_dir(export) / "timings.json").exists()


def run_legacy(legacy: Path, export: Path) -> None:
    out = out_dir(export)
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.json"):  # a run cut off earlier: start clean
        old.unlink()
    t = time.perf_counter()
    print(f"{time.strftime('%H:%M:%S')} start {export.stem}", flush=True)
    with open(out / "run.log", "w", encoding="utf-8") as log:
        subprocess.run(
            [
                sys.executable,
                "-u",
                str(HERE / "legacy_run.py"),
                str(legacy),
                str(export),
                str(out),
                "single",
            ],  # one import, as a user does it: minutes instead of half an hour
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    state = "done" if legacy_done(export) else "FAILED (see run.log)"
    print(f"{time.strftime('%H:%M:%S')} {state} {export.stem} in Excel, {time.perf_counter() - t:.0f} s", flush=True)


def compare(export: Path) -> str:
    out = out_dir(export)
    if not legacy_done(export):
        return f"{export.stem}: no finished legacy run"
    result = subprocess.run(
        [sys.executable, str(HERE / "legacy_compare.py"), str(export), str(out)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=ENV,
    )
    text = result.stdout + result.stderr
    (out / "comparison.txt").write_text(text, encoding="utf-8")
    lines = text.splitlines()
    dialogs = out / "dialogs.json"
    n_dialogs = dialogs.read_text(encoding="utf-8").count('"title"') if dialogs.exists() else 0
    return f"{export.stem}: {lines[-1] if lines else 'no comparison output'}; {n_dialogs} dialog(s) answered"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("legacy", type=Path)
    parser.add_argument("exports", type=Path, nargs="+")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--compare-only", action="store_true", help="don't run Excel; compare finished runs")
    args = parser.parse_args()
    todo = [] if args.compare_only else [e for e in args.exports if not legacy_done(e)]
    print(
        f"{len(args.exports) - len(todo)} of {len(args.exports)} exports already run in Excel; {len(todo)} to go",
        flush=True,
    )
    with ThreadPoolExecutor(args.workers) as pool:
        list(pool.map(lambda e: run_legacy(args.legacy, e), todo))
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        lines = list(pool.map(compare, args.exports))
    summary = "\n".join(lines)
    Path("out/legacy-batch-summary.txt").write_text(summary + "\n", encoding="utf-8")
    print("\n" + summary)


if __name__ == "__main__":
    main()
