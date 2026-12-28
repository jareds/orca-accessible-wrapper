"""orca_engine.py - runs OrcaSlicer's engine without its window.

The user presses "Slice now", OrcaSlicer's own command line does the
work invisibly, and the result comes back as a plain-language report.

- `--slice N --export-3mf out.gcode.3mf project.3mf`: 0 slices every
  plate, N that plate alone. The output name is relative and the
  working directory is the run's own folder.
- The exit code means something: 0 on success, anything else a failure.
  The reason is in result.json (error_string), which OrcaSlicer writes
  into the working directory; without it, the log's last meaningful
  line is quoted.
- The report's numbers live INSIDE the produced .gcode.3mf:
  Metadata/slice_info.config carries, per plate, prediction (seconds),
  weight (grams), one <filament> per slot with used_g, the object
  names, and an "outside" flag.

Each run gets its own folder under `sliced` next to the project file,
holding the .gcode.3mf and the captured output. The folder name says
what and when. Old runs are pruned, newest KEEP_RUNS kept, like backups.

Nothing here runs except from the user pressing "Slice now"; a job can
be cancelled at any time and gives up on its own after TIMEOUT_S.
"""

import datetime
import json
import re
import shutil
import subprocess
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import noconsole

# One slice can legitimately take many minutes on a full plate; an
# hour means something is wrong.
TIMEOUT_S = 60 * 60
KEEP_RUNS = 10
RESULT_NAME = "result.json"
CLI_LOG_NAME = "cli-output.txt"


def build_command(exe, project_path, plate, out_name):
    """The command line (its own function so tests can stand in a
    fake). plate 0 = all plates, N = that plate only."""
    return [str(exe), "--slice", str(plate),
            "--export-3mf", out_name, str(project_path)]


class SliceJob:
    """One headless slice run, in a background thread.

    status is one of: running, done, failed, cancelled, timeout.
    report holds the parsed result once the run ends (also for
    failures - the engine's own error_string lives there).
    """

    def __init__(self, exe, project_path, plate=0, on_finish=None,
                 engine_input=None, engine_plate=None):
        """engine_input / engine_plate: the file and plate the engine
        actually slices, when that is not the project itself - a
        one-plate copy of a multi-plate project (sliced as its plate
        1). The output is still named and filed after the project, and
        plate stays the number the user chose. A given engine_input is
        temporary: its folder is deleted when the job ends."""
        self.exe = str(exe)
        self.project_path = Path(project_path)
        self.plate = int(plate)
        self.engine_input = Path(engine_input or project_path)
        self.engine_plate = (self.plate if engine_plate is None
                             else int(engine_plate))
        self._temporary_input = engine_input is not None
        self.status = "running"
        self.report = None
        self._on_finish = on_finish
        self.started_at = datetime.datetime.now()
        self._t0 = time.monotonic()
        self._elapsed_final = None
        self._process = None
        self._cancel = threading.Event()
        self._lock = threading.Lock()

        stamp = self.started_at.strftime("%Y-%m-%d %H.%M.%S")
        stem = self.project_path.stem
        self.out_dir = (self.project_path.parent / "sliced"
                        / f"{stamp} {stem}")
        self.out_name = f"{stem}.gcode.3mf"

        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    # ------------------------------------------------------------ queries

    def elapsed(self):
        """Whole seconds since the job started (frozen once it ends)."""
        if self._elapsed_final is not None:
            return self._elapsed_final
        return int(time.monotonic() - self._t0)

    def output_file(self):
        """Path of the printable .gcode.3mf, or None if never produced."""
        path = self.out_dir / self.out_name
        return path if path.is_file() else None

    def describe(self):
        """One plain-language line for the progress live region."""
        e = self.elapsed()
        if self.status == "running":
            return (f"Slicing... {e} second{'s' if e != 1 else ''} "
                    "elapsed.")
        if self.status == "done":
            return f"Slicing finished after {e} seconds."
        if self.status == "cancelled":
            return "Slicing was cancelled."
        if self.status == "timeout":
            return (f"Slicing gave up after {TIMEOUT_S // 60} minutes - "
                    "something is wrong; see the report.")
        problem = (self.report or {}).get("error_string") or \
            (self.report or {}).get("problem") or "unknown problem"
        return f"Slicing failed: {problem}"

    # ------------------------------------------------------------ control

    def cancel(self):
        """Stop the engine; the run folder keeps whatever was written."""
        self._cancel.set()
        with self._lock:
            proc = self._process
        if proc and proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass

    # ---------------------------------------------------------- internals

    def _run(self):
        try:
            self.out_dir.mkdir(parents=True, exist_ok=True)
            cmd = build_command(self.exe, self.engine_input,
                                self.engine_plate, self.out_name)
            log_path = self.out_dir / CLI_LOG_NAME
            with open(log_path, "wb") as log:
                log.write((" ".join(cmd) + "\r\n\r\n").encode("utf-8"))
                log.flush()
                with self._lock:
                    self._process = subprocess.Popen(
                        cmd, cwd=str(self.out_dir),
                        stdout=log, stderr=subprocess.STDOUT,
                        stdin=subprocess.DEVNULL, **noconsole.hidden())
                try:
                    self._process.wait(timeout=TIMEOUT_S)
                except subprocess.TimeoutExpired:
                    self._process.kill()
                    self._process.wait(timeout=30)
                    self._finish("timeout", {
                        "problem": "The slicer did not finish within "
                                   f"{TIMEOUT_S // 60} minutes and was "
                                   "stopped."})
                    return
            if self._cancel.is_set():
                self._finish("cancelled", {
                    "problem": "Cancelled before the slicer finished."})
                return
            self._finish_from_result()
        except OSError as e:
            self._finish("failed", {
                "problem": f"The slicer engine could not be started "
                           f"({e}). Check the slicer path on the "
                           "Settings page."})

    def _finish_from_result(self):
        """Judge the run by the exit code and the produced file's own
        slice information."""
        rc = self._process.returncode if self._process else None
        out = self.output_file()
        if rc == 0 and out:
            try:
                report = parse_sliced_3mf(out)
            except Exception as e:
                report = _failure_report(rc, (
                    "The engine produced a file whose slice "
                    f"information could not be read ({e})."))
            report["out_dir"] = str(self.out_dir)
            self._finish("done" if report["ok"] else "failed", report)
            return
        problem = failure_reason(self.out_dir / RESULT_NAME,
                                 self.out_dir / CLI_LOG_NAME, rc)
        report = _failure_report(rc, problem)
        report["out_dir"] = str(self.out_dir)
        self._finish("failed", report)

    def wait(self, timeout=None):
        """Block until the job's thread has ended (used after cancel)."""
        self._thread.join(timeout)

    def _finish(self, status, report):
        self._elapsed_final = int(time.monotonic() - self._t0)
        self.report = report
        if self._temporary_input:
            shutil.rmtree(self.engine_input.parent, ignore_errors=True)
        self.status = status
        prune_runs(self.project_path)
        if self._on_finish:
            try:
                self._on_finish(self)
            except Exception:
                pass  # a logging callback must never kill the worker


def stated_error(result_path):
    """The reason OrcaSlicer wrote into result.json, or "". Its log only
    says "run found error, return -24, exit..." for the same failure."""
    try:
        raw = json.loads(result_path.read_text(encoding="utf-8"))
        if raw.get("return_code"):
            return str(raw.get("error_string") or "").strip()
    except (OSError, ValueError, AttributeError):
        pass
    return ""


def failure_reason(result_path, log_path, rc):
    """Why a run failed, in the engine's own words: result.json's
    reason, and its last printed line, which names the setting where
    result.json only says "There are some incorrect slicing parameters"
    ("Layer height cannot exceed nozzle diameter")."""
    said = [s for s in (stated_error(result_path), last_words(log_path)) if s]
    if said:
        return " ".join(dict.fromkeys(said))
    return ("The engine stopped without an error message "
            + (f"(exit code {rc}). " if rc is not None else ". ")
            + "Its captured output is kept with the run.")


def _failure_report(rc, problem):
    return {
        "ok": False,
        "return_code": rc,
        "error_string": problem,
        "plates": [],
        "total_time_s": 0.0,
        "total_grams": 0.0,
        "warnings": [],
    }


def parse_sliced_3mf(path):
    """Metadata/slice_info.config of a produced .gcode.3mf -> the
    report the slice report page renders."""
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("Metadata/slice_info.config"))
    report = {
        "ok": True,
        "return_code": 0,
        "error_string": "",
        "plates": [],
        "total_time_s": 0.0,
        "total_grams": 0.0,
        "warnings": [],
    }
    for plate in root.iter("plate"):
        meta = {m.get("key"): m.get("value")
                for m in plate.findall("metadata")}
        pid = meta.get("index") or "1"
        time_s = float(meta.get("prediction") or 0.0)
        filaments = []
        for f in plate.findall("filament"):
            try:
                slot = int(f.get("id"))
            except (TypeError, ValueError):
                slot = f.get("id")
            filaments.append(
                {"slot": slot, "grams": float(f.get("used_g") or 0.0)})
        objects = [{"name": o.get("name") or f"object {o.get('id')}",
                    "triangles": None}
                   for o in plate.findall("object")]
        warning = ""
        if str(meta.get("outside", "")).lower() == "true":
            warning = ("Something on this plate ends outside the "
                       "printable area.")
        report["plates"].append({
            "id": pid,
            "time_s": time_s,
            "filaments": filaments,
            "features": [],   # the output has no breakdown
            "objects": objects,
            "warning": warning,
        })
        report["total_time_s"] += time_s
        report["total_grams"] += sum(f["grams"] for f in filaments)
        if warning:
            report["warnings"].append(f"Plate {pid}: {warning}")
    return report


# Lines in the CLI log that carry no information about what went wrong.
_NOISE = re.compile(
    r"OpenGL probe|Initializing StaticPrintConfigs|"
    r"Function took|^\s*$|"
    r"run found error")
# The "[stamp] [thread] [level]" prefix in front of every logged line.
_PREFIX = re.compile(r"^\[[^\]]*\]\s*\[[^\]]*\]\s*\[\w+\]\s*")


def last_words(log_path):
    """The engine's last meaningful printed line, or "" (a crash says
    nothing at all)."""
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    # The log's first line is the echoed command, never engine output.
    for line in reversed(text.splitlines()[1:]):
        line = _PREFIX.sub("", line).strip()
        if line and not _NOISE.search(line):
            return "" if "start memory info" in line else line
    return ""


def friendly_duration(seconds):
    """9862 -> '2 hours 44 minutes'; always words, never a clock face."""
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds} second{'s' if seconds != 1 else ''}"
    minutes = round(seconds / 60)
    if minutes < 60:
        return f"{minutes} minute{'s' if minutes != 1 else ''}"
    hours, minutes = divmod(minutes, 60)
    text = f"{hours} hour{'s' if hours != 1 else ''}"
    if minutes:
        text += f" {minutes} minute{'s' if minutes != 1 else ''}"
    return text


def prune_runs(project_path, keep=KEEP_RUNS):
    """Keep the newest run folders, exactly like the backups folder."""
    sliced = Path(project_path).parent / "sliced"
    try:
        runs = sorted((d for d in sliced.iterdir() if d.is_dir()),
                      key=lambda d: d.name, reverse=True)
    except OSError:
        return
    for old in runs[keep:]:
        shutil.rmtree(old, ignore_errors=True)
