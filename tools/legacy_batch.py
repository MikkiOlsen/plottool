"""Run the legacy Excel tool on many AGS exports at the same time, and compare each with this tool.

    uv run --with pywin32 python tools/legacy_batch.py LEGACY.xlsm data/hypothesis/*.xlsx --workers 6

Each export gets its own Excel process and workbook copy (tools/legacy_run.py, which also answers
the macros' error dialogs) and its own folder out/legacy-<name>/ with run.log, dialogs.json and
comparison.txt. A summary is printed and written to out/legacy-batch-summary.txt.
Each Excel instance needs about 1-1.5 GB of memory.
"""

import argparse
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run_one(legacy: Path, export: Path) -> str:
    out = Path("out") / f"legacy-{export.stem}"
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.json"):
        old.unlink()
    t = time.perf_counter()
    print(f"{time.strftime('%H:%M:%S')} start {export.stem}", flush=True)
    with open(out / "run.log", "w", encoding="utf-8") as log:
        subprocess.run([sys.executable, "-u", str(HERE / "legacy_run.py"), str(legacy), str(export), str(out),
                        "single"],  # one import, as a user does it: minutes instead of half an hour
                       stdout=log, stderr=subprocess.STDOUT)
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    with open(out / "comparison.txt", "w", encoding="utf-8") as cmp:
        subprocess.run([sys.executable, str(HERE / "legacy_compare.py"), str(export), str(out)],
                       stdout=cmp, stderr=subprocess.STDOUT, env=env)
    lines = (out / "comparison.txt").read_text(encoding="utf-8").splitlines()
    result = lines[-1] if lines else "no comparison output"
    n_dialogs = (out / "dialogs.json").read_text(encoding="utf-8").count('"title"') if (out / "dialogs.json").exists() else 0
    line = f"{export.stem}: {result}; {n_dialogs} dialog(s) answered; {time.perf_counter() - t:.0f} s"
    print(f"{time.strftime('%H:%M:%S')} done  {line}", flush=True)
    return line


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("legacy", type=Path)
    parser.add_argument("exports", type=Path, nargs="+")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    with ThreadPoolExecutor(args.workers) as pool:
        lines = list(pool.map(lambda e: run_one(args.legacy, e), args.exports))
    summary = "\n".join(lines)
    Path("out/legacy-batch-summary.txt").write_text(summary + "\n", encoding="utf-8")
    print("\n" + summary)


if __name__ == "__main__":
    main()
