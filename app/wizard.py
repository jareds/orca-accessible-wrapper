"""wizard.py - the setup wizard: choose your printer, then one step
per page until Orca-Accessible-Wrapper is ready to use.

Asked for by Edis 2026-10-10, before the first public release: a new
user must be told exactly what to do - install the slicer and save
one project. It replaces the old three-question first-run page (which
stays as Settings) and is reachable again from Help and from Settings.

Only four printers have been tested with Orca-Accessible-Wrapper so far: the
Bambu Lab X1 Carbon and H2C, the Prusa Core One and the Creality K2
Plus. Every other choice says plainly that it is untested so far -
the wizard must never claim more than has been tried.

The steps per slicer are data here; webui renders them and server
routes them. Step kinds:

- info     text and a "Done - next step" button
- folders  the projects folder and the slicer program (the same save
           as Settings)
- project  save one project from the slicer into the projects
           folder; Orca-Accessible-Wrapper lists what it finds there
- finish   what Orca-Accessible-Wrapper found, and Finish

Everything is stdlib-only, like the rest of Orca-Accessible-Wrapper.
"""

import json
import re
import zipfile
from html import escape as esc
from pathlib import Path

# (id, shown name, slicer id, tested in the house)
PRINTERS = [
    ("x1c", "Bambu Lab X1 Carbon", "bambu", True),
    ("h2c", "Bambu Lab H2C", "bambu", True),
    ("bambu-other", "Another Bambu Lab printer (P1S, P1P, A1, A1 mini, "
     "X1E, H2D and others)", "bambu", False),
    ("coreone", "Prusa Core One", "prusa", True),
    ("prusa-other", "Another Prusa printer with PrusaLink (MK4, MK4S, "
     "MK3.9, XL, MINI and others)", "prusa", False),
    ("k2plus", "Creality K2 Plus", "creality", True),
    ("creality-other", "Another Creality printer on Creality OS (K1, "
     "K1 Max, K2, Ender-3 V3, Hi and others)", "creality", False),
    ("anycubic", "An Anycubic printer, with Anycubic Slicer Next",
     "anycubic", False),
    ("orca", "Another printer, with OrcaSlicer", "orca", False),
]

CONFIG_KEY = "wizard_printer"
DONE_KEY = "wizard_done"

# Where each slicer is downloaded: the maker's own site and where to
# look on it (deep links move; the sites' menus are stable).
DOWNLOADS = {
    "bambu": "bambulab.com, under Download, then Bambu Studio",
    "prusa": "prusa3d.com, under Software, then PrusaSlicer",
    "creality": "creality.com, under Download, then Creality Print",
    "anycubic": "anycubic.com, under Download, then Anycubic Slicer Next",
    "orca": "github.com/SoftFever/OrcaSlicer, under Releases",
}

SLICER_NAMES = {
    "bambu": "Bambu Studio",
    "prusa": "PrusaSlicer",
    "creality": "Creality Print",
    "anycubic": "Anycubic Slicer Next",
    "orca": "OrcaSlicer",
}

# The step lists.
STEPS = {
    slicer: ["install", "folders", "project", "finish"]
    for slicer in SLICER_NAMES
}

KINDS = {
    "install": "info", "folders": "folders", "project": "project", "finish": "finish",
}

TITLES = {
    "install": "Install {slicer} and set up your printer in it",
    "folders": "Where Orca-Accessible-Wrapper keeps your projects",
    "project": "Save your first project from {slicer}",
    "finish": "Check and finish",
}


def choice(printer_id):
    """(id, name, slicer, tested) for a printer id, or None."""
    for entry in PRINTERS:
        if entry[0] == printer_id:
            return entry
    return None


def steps_for(printer_id):
    """The step names for a printer id ([] for an unknown one)."""
    found = choice(printer_id)
    return list(STEPS[found[2]]) if found else []


def title(step, slicer):
    return TITLES[step].format(slicer=SLICER_NAMES.get(slicer, slicer))


# ------------------------------------------------------------ texts

def _sighted_help_note(slicer_name):
    return (f"<p>Parts of {esc(slicer_name)}'s own first-start screens "
            "are hard or impossible to use with a screen reader. If you "
            "get stuck there, this is the one time a sighted helper "
            "is worth asking for: it is needed once, and Orca-Accessible-Wrapper "
            "does the rest from then on.</p>")


def install_html(printer_id):
    """The first step's text for a printer choice."""
    _pid, name, slicer, tested = choice(printer_id)
    slicer_name = SLICER_NAMES[slicer]
    url = DOWNLOADS[slicer]
    tested_html = (
        f"<p><strong>{esc(name)}</strong> has been tested with "
        "Orca-Accessible-Wrapper from start to finish.</p>" if tested else
        f"<p><strong>{esc(name)}</strong> has not been tested with "
        "Orca-Accessible-Wrapper yet. It uses the same slicer as a tested one, so it is expected to "
        "work, but nobody has tried it. If something does not work, "
        "the Diagnostics page has the details to report.</p>")
    common = (f"<li>Download {esc(slicer_name)} from its maker's site: "
              f"<strong>{esc(url)}</strong>. Install it with the "
              "standard options. Orca-Accessible-Wrapper finds it in the standard "
              "install folder by itself.")
    if slicer == "bambu":
        steps = f"""
<ol>
{common}</li>
<li>Start Bambu Studio once. Sign in with your Bambu Lab account and
let it finish its first-start questions (region, printer models,
filaments).</li>
<li>Close Bambu Studio (<kbd>Alt+F4</kbd>).</li>
</ol>
<h2>What Orca-Accessible-Wrapper does</h2>
<p>All settings, the plate, slicing, the slice report and the layer
preview happen in Orca-Accessible-Wrapper, with the slicer's own engine. You get
a G-code file; taking it to the printer is up to you.</p>"""
    elif slicer == "prusa":
        steps = f"""
<ol>
{common}</li>
<li>Start PrusaSlicer once. Its Configuration Wizard opens by itself:
choose your printer model (for example <strong>Core One</strong>)
and the filaments you use, then finish the wizard.</li>
<li>Close PrusaSlicer (<kbd>Alt+F4</kbd>).</li>
</ol>
<h2>What Orca-Accessible-Wrapper does</h2>
<p>All settings, the plate, slicing, the slice report and the layer
preview happen in Orca-Accessible-Wrapper, with the slicer's own engine. You get
a G-code file; taking it to the printer is up to you.</p>"""
    elif slicer == "creality":
        steps = f"""
<ol>
{common} Orca-Accessible-Wrapper is tested with Creality Print 7.</li>
<li>Start Creality Print once and choose your printer model in its
first-start questions.</li>
<li>Close Creality Print (<kbd>Alt+F4</kbd>).</li>
</ol>
<h2>What Orca-Accessible-Wrapper does</h2>
<p>All settings, the plate, slicing, the slice report and the layer
preview happen in Orca-Accessible-Wrapper, with the slicer's own engine. You get
a G-code file; taking it to the printer is up to you.</p>"""
    else:
        steps = f"""
<ol>
{common}</li>
<li>Start {esc(slicer_name)} once, choose your printer model in its
first-start questions, and make sure you can print from it the usual
way.</li>
<li>Close {esc(slicer_name)} (<kbd>Alt+F4</kbd>).</li>
</ol>
<h2>What Orca-Accessible-Wrapper does</h2>
<p>All settings, the plate, slicing, the slice report and the layer
preview happen in Orca-Accessible-Wrapper, with the slicer's own engine. You get
a G-code file; taking it to the printer is up to you.</p>"""
    return tested_html + steps + _sighted_help_note(slicer_name)


def project_html(slicer, projects_dir, texts, model_file_available=True):
    """The save-one-project step's text. model_file_available: the
    slicer's engine can build a new job from a model file (not
    Creality Print's - its raw-model import crashes upstream)."""
    slicer_name = SLICER_NAMES[slicer]
    shortcuts = getattr(texts, "SHORTCUTS", {}) or {}
    import_keys = shortcuts.get("import", "Ctrl+I")
    save_keys = shortcuts.get("save_project_as", "Ctrl+Shift+S")
    if model_file_available:
        later = ("<p>From then on, a new job starts in Orca-Accessible-Wrapper from "
                 "just a model file, and the slicer window is not needed "
                 "to make projects.</p>")
    else:
        later = (f"<p>One thing is different with {esc(slicer_name)}: "
                 "its engine cannot turn a model file into a project by "
                 "itself, so <strong>only creating the project</strong> "
                 f"happens in {esc(slicer_name)}, for every new job. "
                 "Everything after that - the settings, slicing and the "
                 "report - happens in Orca-Accessible-Wrapper.</p>")
    return f"""
<p>Orca-Accessible-Wrapper builds every new print job on a project you saved in
{esc(slicer_name)} for that printer - that is where the printer's
settings, the print profile and your filaments come from. So the very
first project is made in {esc(slicer_name)}, once:</p>
<ol>
<li>Start {esc(slicer_name)}. It can take a while to appear; check with
<kbd>Alt+Tab</kbd>.</li>
<li>Check that your printer is the one selected in it.</li>
<li>Press <kbd>{esc(import_keys)}</kbd> and choose any model file (an
STL, 3MF, STEP or OBJ). This is an ordinary Windows file dialog.</li>
<li>Press <kbd>{esc(save_keys)}</kbd> (Save project as) and save the
project into your Orca-Accessible-Wrapper projects folder:
<strong>{esc(projects_dir)}</strong></li>
<li>Close {esc(slicer_name)} (<kbd>Alt+F4</kbd>).</li>
<li>Come back here and press <strong>Check the projects folder</strong>.
</li>
</ol>
{later}
"""


# ------------------------------------------------------------ checks

_PRUSA_PRINTER = re.compile(r"^;\s*printer_settings_id\s*=\s*(.+)$",
                            re.MULTILINE)


def project_printer(path):
    """The printer a saved project was made for, read from the 3MF
    (Bambu, Orca, Creality, Anycubic: Metadata/project_settings.config;
    PrusaSlicer: Metadata/Slic3r_PE.config); "" when unreadable."""
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            if "Metadata/project_settings.config" in names:
                data = json.loads(z.read("Metadata/project_settings.config")
                                  .decode("utf-8", "replace"))
                value = data.get("printer_settings_id", "")
                if isinstance(value, list):
                    value = value[0] if value else ""
                return str(value).strip()
            if "Metadata/Slic3r_PE.config" in names:
                text = z.read("Metadata/Slic3r_PE.config").decode(
                    "utf-8", "replace")
                found = _PRUSA_PRINTER.search(text)
                return found.group(1).strip() if found else ""
    except (OSError, ValueError, zipfile.BadZipFile, KeyError):
        return ""
    return ""


def saved_projects(projects_dir, limit=5):
    """[(file name, printer)] for the newest project files in the
    folder - sliced results (.gcode.3mf) left out."""
    try:
        folder = Path(projects_dir)
        files = [p for p in folder.glob("*.3mf")
                 if not p.name.lower().endswith(".gcode.3mf")]
        files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return []
    return [(p.name, project_printer(p)) for p in files[:limit]]
