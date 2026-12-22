"""Run the legacy Excel tool on an AGS export and dump everything it produces to JSON.

Windows + Excel only. Works on a copy of the workbook; the original is never opened.

    uv run --with pywin32 python tools/legacy/legacy_run.py LEGACY.xlsm data/legacy-export.xlsx out/legacy

Steps, as a user would do them: set the database path in Settings, import the datasets
(modImportData.proGetData, in batches: importing all of them in one go crashed Excel), then
rebuild both dashboards chart by chart with the steps of "Apply filter" (ReactToSlicers stops with
a run-time error on its own). Then read back every chart series
(values and formatting), every pivot table and every imported data table. A watchdog thread
answers the dialogs the macros open (VBA run-time errors, message boxes) and logs them in
dialogs.json, so nobody has to press "End".
"""

import json
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pythoncom
import win32com.client
import win32con
import win32gui
import win32process

BATCHES = [
    ["LNMC", "LLPL", "GRAG", "GRAT", "ISPT", "IVAN"],
    ["RUCS_WETH", "RUCS_GEO", "RUCS_YNG", "RUCS_DEN"],
    ["RWCO", "RDEN", "RDEN_DEN", "RTEN", "IDEN", "CORE", "FRAC"],
    ["WETH", "WETH_CL", "GEOL"],
]
CHART_SHEETS = ["Dashboard_Soil", "Dashboard_Rock", "Tables_Rock"]
PIVOT_SHEETS = ["Tables_Soil", "Tables_Rock"]


# Buttons the watchdog presses, best first: "End" on a VBA run-time error, else OK / No / Cancel.
# English and Danish Office.
BUTTONS = ["end", "afslut", "ok", "no", "nej", "cancel", "annuller"]


class DialogWatchdog(threading.Thread):
    """Answers the dialogs the legacy macros open (VBA run-time errors, message boxes), so a run
    never waits for someone to press a button, and logs what each dialog said."""

    def __init__(self, pid: int, log_file: Path):
        super().__init__(daemon=True)
        self.pid, self.log_file, self.seen = pid, log_file, {}
        self.stop = threading.Event()

    def run(self):
        while not self.stop.wait(1.0):
            try:
                win32gui.EnumWindows(self._check, None)
            except Exception:
                pass

    def _check(self, hwnd, _):
        if not win32gui.IsWindowVisible(hwnd) or win32gui.GetClassName(hwnd) != "#32770":
            return True
        if win32process.GetWindowThreadProcessId(hwnd)[1] != self.pid:
            return True
        texts, buttons = [], {}

        def child(c, _):
            text = win32gui.GetWindowText(c)
            if win32gui.GetClassName(c) == "Button" and win32gui.IsWindowEnabled(c):
                buttons[text.replace("&", "").strip().lower()] = c
            elif text:
                texts.append(text)
            return True

        win32gui.EnumChildWindows(hwnd, child, None)
        press = next((b for b in BUTTONS if b in buttons), None)
        if hwnd not in self.seen:
            entry = {
                "time": time.strftime("%H:%M:%S"),
                "title": win32gui.GetWindowText(hwnd),
                "text": texts,
                "pressed": press,
            }
            self.seen[hwnd] = entry
            print(f"DIALOG {entry['title']!r}: {' | '.join(texts)} -> pressed {press!r}", flush=True)
            self.log_file.write_text(
                json.dumps(list(self.seen.values()), indent=1, ensure_ascii=False), encoding="utf-8"
            )
        if press:
            win32gui.PostMessage(buttons[press], win32con.BM_CLICK, 0, 0)
        return True


def plain(v):
    """COM values -> JSON-able (tuples of tuples, pywintypes datetimes, error ints)."""
    if isinstance(v, (tuple, list)):
        return [plain(x) for x in v]
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    return str(v)


def series_info(ser) -> dict:
    out = {"name": ser.Name, "plot_order": ser.PlotOrder, "chart_type": ser.ChartType}
    for key, get in [
        ("x", lambda: ser.XValues),
        ("y", lambda: ser.Values),
        ("marker", lambda: ser.MarkerStyle),
        ("size", lambda: ser.MarkerSize),
        ("fill", lambda: ser.MarkerBackgroundColor),
        ("edge", lambda: ser.MarkerForegroundColor),
        ("line_visible", lambda: ser.Format.Line.Visible),
        ("line_colour", lambda: ser.Format.Line.ForeColor.RGB),
        ("line_weight", lambda: ser.Format.Line.Weight),
        ("line_dash", lambda: ser.Format.Line.DashStyle),
        ("formula", lambda: ser.Formula),
    ]:
        try:
            out[key] = plain(get())
        except Exception as e:
            out[key] = f"<{type(e).__name__}>"
    return out


def axis_info(chart, kind) -> dict:
    try:
        ax = chart.Axes(kind)
    except Exception:
        return {}
    out = {}
    for key, get in [
        ("min", lambda: ax.MinimumScale),
        ("max", lambda: ax.MaximumScale),
        ("min_auto", lambda: ax.MinimumScaleIsAuto),
        ("max_auto", lambda: ax.MaximumScaleIsAuto),
        ("log", lambda: ax.ScaleType == -4133),
        ("reversed", lambda: ax.ReversePlotOrder),
        ("title", lambda: ax.AxisTitle.Text if ax.HasTitle else None),
    ]:
        try:
            out[key] = plain(get())
        except Exception as e:
            out[key] = f"<{type(e).__name__}>"
    return out


def dump(wb, out: Path) -> None:
    charts = {}
    for sh in CHART_SHEETS:
        for co in wb.Sheets(sh).ChartObjects():
            ch = co.Chart
            charts[co.Name] = {
                "sheet": sh,
                "alt_text": co.ShapeRange.AlternativeText,
                "title": ch.ChartTitle.Text if ch.HasTitle else None,
                "width": co.Width,
                "height": co.Height,
                "x_axis": axis_info(ch, 1),
                "y_axis": axis_info(ch, 2),
                "series": [series_info(s) for s in ch.FullSeriesCollection()],
            }
    pivots = {}
    for sh in PIVOT_SHEETS:
        for pt in wb.Sheets(sh).PivotTables():
            top = pt.TableRange1.Row
            # the title the sheet shows above the pivot (two rows up), for mapping to the new tables
            label = wb.Sheets(sh).Cells(max(1, top - 2), pt.TableRange1.Column).Value
            pivots[f"{sh}!{pt.Name}"] = {
                "address": pt.TableRange1.Address,
                "label": plain(label),
                "values": plain(pt.TableRange1.Value),
            }
    tables = {}
    for ws in wb.Worksheets:
        if ws.ListObjects.Count and ws.Name not in ("Settings", "Dashboard_Soil", "Dashboard_Rock"):
            lo = ws.ListObjects(1)
            tables[ws.Name] = plain(lo.Range.Value)
    out.mkdir(parents=True, exist_ok=True)
    (out / "charts.json").write_text(json.dumps(charts, indent=1, ensure_ascii=False), encoding="utf-8")
    (out / "pivots.json").write_text(json.dumps(pivots, indent=1, ensure_ascii=False), encoding="utf-8")
    (out / "tables.json").write_text(json.dumps(tables, ensure_ascii=False), encoding="utf-8")


RPC_E_CALL_REJECTED = -2147418111  # Excel is still busy (e.g. refreshing queries) and refuses the call


def when_ready(call, tries: int = 120):
    """Call an Excel method, waiting while Excel rejects the call because it is busy."""
    for _ in range(tries - 1):
        try:
            return call()
        except pythoncom.com_error as e:
            if e.hresult != RPC_E_CALL_REJECTED:
                raise
            time.sleep(5)
    return call()


def import_batch(xl, wb, batch, timings, failed) -> None:
    """Import a batch; if the macro fails, retry one dataset at a time and record the failures."""
    t = time.perf_counter()
    try:
        xl.Run("proGetData", batch)
    except Exception as e:
        if len(batch) == 1:
            failed[batch[0]] = str(e)
            print(f"legacy import FAILED for {batch[0]}: {e}", flush=True)
            return
        for name in batch:
            import_batch(xl, wb, [name], timings, failed)
        return
    when_ready(xl.CalculateUntilAsyncQueriesDone)
    timings["import " + ",".join(batch)] = round(time.perf_counter() - t, 1)
    print(f"imported {batch} in {timings['import ' + ','.join(batch)]} s", flush=True)
    wb.Save()


def rebuild_dashboard(xl, wb, dash: str, failed: dict) -> None:
    """What "Apply filter" (ReactToSlicers) does with every slicer on "All", one chart at a time,
    so a chart the legacy macro fails on is recorded instead of stopping the rest:
    proCategorize per chart (proResetCategories), then proCheckLegend and proOrderSeires."""
    ws = wb.Sheets(dash)
    ws.Activate()
    soil_type = dash.removeprefix("Dashboard_")
    for co in ws.ChartObjects():
        parts = co.ShapeRange.AlternativeText.replace(" ", "").replace("\n", "").replace("\r", "").split("#")
        if len(parts) < 5:
            continue
        co.Activate()
        try:
            xl.Run("proCategorize", parts[4], ws, dash, soil_type)
        except Exception as e:
            failed[f"{dash}!{co.Name}"] = str(e)
            print(f"legacy chart FAILED: {co.Name}: {e}", flush=True)
        ws.Activate()
    for macro, arg in (("proCheckLegend", dash), ("proOrderSeires", ws)):
        try:
            xl.Run(macro, arg)
        except Exception as e:
            failed[f"{dash}!{macro}"] = str(e)
            print(f"legacy {macro} FAILED on {dash}: {e}", flush=True)


def main(legacy: Path, export: Path, out: Path, skip: int = 0, single: bool = False) -> None:
    """skip: number of BATCHES already imported into out/legacy_run.xlsm (resume after a failure).
    single: time it as a user would do it: one import of every dataset (except WETH_CL, which
    always fails with an AGS export) and no extra refresh; the dump is the same."""
    out.mkdir(parents=True, exist_ok=True)
    work = out / "legacy_run.xlsm"
    if not skip:
        shutil.copy2(legacy, work)
    pythoncom.CoInitialize()
    xl = win32com.client.DispatchEx("Excel.Application")
    xl.Visible = False
    xl.DisplayAlerts = False
    watchdog = DialogWatchdog(win32process.GetWindowThreadProcessId(xl.Hwnd)[1], out / "dialogs.json")
    watchdog.start()
    timings = {}
    started = time.perf_counter()
    failed_file = out / "failed.json"
    failed = json.loads(failed_file.read_text(encoding="utf-8")) if skip and failed_file.exists() else {}
    try:
        wb = xl.Workbooks.Open(str(work.resolve()))
        wb.Sheets("Settings").ListObjects("tblPath").DataBodyRange.Cells(1, 1).Value = str(export.resolve())
        batches = [[d for b in BATCHES for d in b if d != "WETH_CL"]] if single else BATCHES[skip:]
        for batch in batches:
            import_batch(xl, wb, batch, timings, failed)
        failed_file.write_text(json.dumps(failed, indent=1), encoding="utf-8")
        if not single:  # proGetData already ends with RefreshAll; this one makes sure it's complete
            t = time.perf_counter()
            wb.RefreshAll()
            when_ready(xl.CalculateUntilAsyncQueriesDone)
            timings["refresh all"] = round(time.perf_counter() - t, 1)
        for dash in ("Dashboard_Soil", "Dashboard_Rock"):
            t = time.perf_counter()
            rebuild_dashboard(xl, wb, dash, failed)
            timings["apply filter " + dash] = round(time.perf_counter() - t, 1)
            print(f"rebuilt {dash} in {timings['apply filter ' + dash]} s", flush=True)
        failed_file.write_text(json.dumps(failed, indent=1), encoding="utf-8")
        timings["total, open to charts"] = round(time.perf_counter() - started, 1)
        wb.Save()
        dump(wb, out)
        (out / "timings.json").write_text(json.dumps(timings, indent=1), encoding="utf-8")
        wb.Close(False)
    finally:
        watchdog.stop.set()
        try:
            xl.Quit()
        except Exception:
            pass
        del xl
        time.sleep(5)  # give Excel time to close, then make sure this run's instance is gone
        subprocess.run(["taskkill", "/PID", str(watchdog.pid), "/F"], capture_output=True)


if __name__ == "__main__":
    extra = sys.argv[4] if len(sys.argv) > 4 else "0"
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        Path(sys.argv[3]),
        0 if extra == "single" else int(extra),
        single=extra == "single",
    )
