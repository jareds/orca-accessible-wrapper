"""orca_engine.py - runs OrcaSlicer's engine without its window.

The user presses "Slice now", OrcaSlicer's own command line does the
work invisibly, and the result comes back as a plain-language report.

- `--slice N --export-3mf out.gcode.3mf project.3mf`: 0 slices every
  plate, N that plate alone. The output name is relative and the
  working directory is the run's own folder.
- The exit code means something: 0 on success, anything else a failure.
  The reason is in result.json (error_string), which OrcaSlicer writes
  into the working directory, but on Linux only. On Windows the exit
  code stands for the same reason (EXIT_REASONS). Without either, the
  log's last meaningful line is quoted.
- OrcaSlicer's warnings are in the log file it is asked to write
  (ENGINE_LOG_NAME). result.json has only some of them, and only on
  Linux. Read from src/OrcaSlicer.cpp of 2.5.4 and tried on Linux.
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
ENGINE_LOG_NAME = "orcaslicer-log.txt"


def build_command(exe, project_path, plate, out_name):
    """The command line (its own function so tests can stand in a
    fake). plate 0 = all plates, N = that plate only."""
    # Level 2 is errors and warnings.
    return [str(exe), "--debug", "2", "--logfile", ENGINE_LOG_NAME,
            "--slice", str(plate),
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
        self._project_state = self._stat_project()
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

    def _stat_project(self):
        try:
            st = self.project_path.stat()
        except OSError:
            return None
        return st.st_mtime_ns, st.st_size

    def project_changed(self):
        """True when the project was written after this slice began."""
        now = self._stat_project()
        return now is None or now != self._project_state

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
            report["warnings"] += self._engine_warnings()
            self._finish("done" if report["ok"] else "failed", report)
            return
        problem = failure_reason(self.out_dir / RESULT_NAME,
                                 self.out_dir / CLI_LOG_NAME, rc)
        report = _failure_report(rc, problem)
        report["out_dir"] = str(self.out_dir)
        report["warnings"] = self._engine_warnings()
        self._finish("failed", report)

    def _engine_warnings(self):
        # A plate sliced alone from a copy is plate 1 to the engine; the
        # user knows it by the number they chose.
        return engine_warnings(self.out_dir / ENGINE_LOG_NAME,
                               self.out_dir / CLI_LOG_NAME,
                               self.plate or None)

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


# OrcaSlicer's own words for its exit codes: "cli_errors" in
# src/OrcaSlicer.cpp and the CLI_ numbers in src/libslic3r/Utils.hpp,
# 2.5.4. Left out: -1, which its Windows starter also returns when it
# cannot load the program and has printed why.
EXIT_REASONS = {
    -2: "Invalid parameters to the slicer.",
    -3: "The input files to the slicer are not found.",
    -4: (
        "File list order to the slicer is invalid. Please make sure the "
        "3mf in the first place."),
    -5: "The input preset file is invalid and can not be parsed.",
    -6: "The input model file to the slicer can not be parsed.",
    -7: "Unsupported printer technology (not FDM).",
    -8: "Unsupported CLI instruction.",
    -9: "Failed copying objects.",
    -10: "Failed scaling an object to fit the plate.",
    -11: "Failed exporting STL files.",
    -12: "Failed exporting OBJ files.",
    -13: "Failed exporting 3mf files.",
    -14: (
        "Out of memory during slicing. Please upload a model with lower "
        "geometry resolution and try again."),
    -15: "The selected printer is not supported.",
    -16: "The selected printer is not compatible with the 3mf.",
    -17: (
        "The selected printer is not compatible with the process preset "
        "in the 3mf."),
    -18: "Invalid parameter value(s) included in the 3mf file.",
    -19: "post_process is not supported under CLI.",
    -20: (
        "The selected printer's bed size is smaller than the bed size "
        "used in the print profile."),
    -21: "An error occurred when auto-arranging object(s).",
    -22: "An error occurred when auto-orienting object(s).",
    -23: (
        "Found modified parameter in printer preset in the 3mf file, "
        "which should not be changed."),
    -24: (
        "Unsupported 3MF version. Please make sure the 3MF file was "
        "created with the official version of Bambu Studio, not a beta "
        "version."),
    -25: "Failed exporting the G-code statistics.",
    -50: (
        "The plate has nothing to slice: it is empty, or no object on it "
        "is both printable and fully inside the print volume."),
    -51: (
        "There are some incorrect slicing parameters in the 3mf. Please "
        "verify the slicing of all plates in Orca Slicer before "
        "uploading."),
    -52: (
        "Some objects are located over the boundary of the heated bed."),
    -53: "Failed creating directory when exporting cache data.",
    -54: "Failed exporting cache data.",
    -55: "Cache data not found.",
    -56: "Cache data can not be parsed.",
    -57: "Failed importing cache data.",
    -58: (
        "Slicing time of a certain plate exceeds the limit. Please "
        "simplify the model or use a larger slicing layer height."),
    -59: (
        "Triangle count of single plate exceeds the limit. Please "
        "simplify the model and try to upload again."),
    -60: "No printable objects to slice after skipping.",
    -61: (
        "Filaments are not compatible with the plate type. Please verify "
        "the slicing of all plates in Orca Slicer before uploading."),
    -62: (
        "The temperature difference of the filaments used is too large. "
        "Please verify the slicing of all plates in Orca Slicer before "
        "uploading."),
    -63: (
        "Object conflicts were detected when using print-by-object mode. "
        "Please verify the slicing of all plates in Orca Slicer before "
        "uploading."),
    -64: (
        "Object conflicts were detected. Please verify the slicing of all"
        " plates in Orca Slicer before uploading."),
    -65: (
        "Some slicing parameters cannot work with Spiral Vase mode. "
        "Please solve the issue in Orca Slicer before uploading."),
    -66: (
        "Some filaments cannot be mapped to correct extruders for multi-"
        "extruder Printer."),
    -67: "Not support printing 2 or more TPU filaments.",
    -68: "Some filaments cannot be printed on the extruder mapped to.",
    -69: (
        "A mixed filament is invalid: its components are different "
        "filament types, or it has no filament of its own."),
    -100: (
        "Failed slicing the model. Please verify the slicing of all "
        "plates on Orca Slicer before uploading."),
    -101: (
        "G-code conflicts detected after slicing. Please make sure the "
        "3mf file can be successfully sliced in the latest Orca Slicer. "
        "If the file slices normally in Orca Slicer, try moving the wipe "
        "tower further from other models, as we use more conservative "
        "parameters for it during upload."),
    -102: (
        "Found G-code in unprintable area of multi-extruder printers "
        "after slicing. Please make sure the 3mf file can be successfully"
        " sliced in the latest Orca Slicer."),
}


def exit_reason(rc):
    """The reason a Windows exit code stands for, or "". Windows reports
    -24 as 4294967272. Other codes say nothing here: Linux cuts them to
    one byte and Python gives a killed program a small negative one, but
    there result.json has the reason."""
    if rc is None or rc < 2 ** 31:
        return ""
    return EXIT_REASONS.get(rc - 2 ** 32, "")


def failure_reason(result_path, log_path, rc):
    """Why a run failed, in the engine's own words: the reason from
    result.json or the exit code, and its last printed line, which names
    the setting where the reason only says "There are some incorrect
    slicing parameters" ("Layer height cannot exceed nozzle diameter")."""
    said = [s for s in (stated_error(result_path) or exit_reason(rc),
                        last_words(log_path)) if s]
    if said:
        return " ".join(dict.fromkeys(said))
    return ("The engine stopped without an error message "
            + (f"(exit code {rc}). " if rc is not None else ". ")
            + "Its captured output is kept with the run.")


# How OrcaSlicer 2.5.4 writes its warnings. A text can go on over more
# lines; the log does not mark where it ends. Only the texts about things
# too close together do so without an end mark.
_WARNINGS = re.compile(
    r"^got warnings: (?P<check>[^\n]*(?:\n[^\n]*(?:too close to|"
    r"Prime tower is)[^\n]*)*)"
    r"|^plate (?P<plate>\d+): found NON_CRITICAL slicing warnings: "
    r"(?P<mild>[^\n]*)"
    r"|^plate (?P<plate2>\d+): found slicing warnings: "
    r"(?P<grave>.*?), no_check=", re.M | re.S)
_REPLACED = re.compile(
    r'^warning: .*: value "(?P<old>.*)" for (?P<key>\w+) is not valid, '
    r'using "(?P<new>.*)" instead', re.M)


def engine_warnings(engine_log, cli_log, plate=None):
    """What OrcaSlicer warned about, in its own words, each once.

    plate: the number to say instead of the engine's own."""
    def text_of(path):
        try:
            return path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    found = [f'The value "{m["old"]}" of the setting {m["key"]} is not '
             f'valid. OrcaSlicer used "{m["new"]}" instead.'
             for m in _REPLACED.finditer(text_of(cli_log))]
    for m in _WARNINGS.finditer(text_of(engine_log)):
        if m["check"] is not None:
            found += [s.strip() for s in m["check"].splitlines()]
            continue
        words = " ".join((m["mild"] or m["grave"] or "").split())
        if words:
            found.append(f"Plate {plate or m['plate'] or m['plate2']}: "
                         f"{words}")
    return [w for w in dict.fromkeys(found) if w]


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
    # Windows without a graphics driver; slicing does not need one.
    r"MESA OpenGL library|System OpenGL library|system opengl32\.dll|"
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
