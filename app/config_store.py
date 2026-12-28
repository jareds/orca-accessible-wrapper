"""config_store.py - Orca-Accessible-Wrapper's saved configuration.

What lives here: which slicer the user chose, where the slicer executable
is, which folder holds the projects, and the list of
recently opened projects. Stored as one small JSON file in the user's
AppData folder so it survives between runs and never touches the internet.

Everything is stdlib-only, like the rest of Orca-Accessible-Wrapper.
"""

import json
import os
import subprocess
from pathlib import Path

import noconsole

# The settings folder: %APPDATA%\Orca-Accessible-Wrapper on Windows,
# orca-accessible-wrapper in the XDG config folder elsewhere.
def _config_dir():
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "Orca-Accessible-Wrapper"
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "orca-accessible-wrapper"


CONFIG_PATH = _config_dir() / "config.json"

# The default projects folder Orca-Accessible-Wrapper offers on first run.
DEFAULT_PROJECTS_DIR = Path.home() / "Documents" / "Orca-Accessible-Wrapper Projects"

# Slicers shown in the first-run picker. The supported flag mirrors
# the backend registry (backends\__init__.py) - a registry test pins
# the two lists together; the rest appear disabled with a "coming
# later" note so the roadmap is visible in the UI itself.
SLICERS = [
    ("bambu", "Bambu Studio", True),
    ("creality", "Creality Print", True),
    ("orca", "OrcaSlicer", True),
    ("prusa", "PrusaSlicer", True),
    ("anycubic", "Anycubic Slicer Next", True),
]

# Standard install locations tried when auto-detecting Bambu Studio.
BAMBU_CANDIDATES = [
    r"C:\Program Files\Bambu Studio\bambu-studio.exe",
    r"C:\Program Files\Bambu Studio\BambuStudio.exe",
    r"C:\Program Files (x86)\Bambu Studio\bambu-studio.exe",
]


def load():
    """Return the saved config as a dict, or {} if none exists yet."""
    try:
        config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return config if isinstance(config, dict) else {}


def save(config):
    """Write the config dict to disk, creating the folder if needed."""
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(
        json.dumps(config, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def is_complete(config):
    """True when setup has answered all three first-run questions."""
    return bool(
        config.get("slicer")
        and config.get("slicer_exe")
        and config.get("projects_dir")
    )


def detect_bambu_exe():
    """Return the first existing standard Bambu Studio path, or None."""
    for candidate in BAMBU_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    return None


def resolve_shortcut(path):
    """The target of a Windows .lnk shortcut, or None (best effort)."""
    escaped = str(path).replace("'", "''")
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "(New-Object -ComObject WScript.Shell).CreateShortcut('"
             + escaped + "').TargetPath"],
            capture_output=True, text=True, timeout=15,
            **noconsole.hidden()).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return out or None


def normalize_exe_path(raw, resolver=None):
    """A pasted program path, cleaned up so the user never has to:
    surrounding quotes stripped, a desktop shortcut (.lnk) resolved
    to the program it points at.

    Returns (path, note): note is a plain-language sentence about
    what was fixed, or "". (Edis pasted a desktop shortcut on
    2026-09-01 and launching it gave WinError 193 - paths are the
    app's job to format, not the user's.)
    """
    path = (raw or "").strip().strip('"').strip("'").strip()
    note = ""
    if path.lower().endswith(".lnk"):
        target = (resolver or resolve_shortcut)(path)
        if target:
            note = (f"The path you gave is a desktop shortcut; it "
                    f"points at {target}, so that is the program "
                    "path Orca-Accessible-Wrapper saved.")
            path = target
        else:
            note = ("The path is a shortcut (.lnk) that could not "
                    "be resolved - give the program's own path "
                    "instead.")
    return path, note


def exe_for(config, slicer_id, detect=None):
    """The program path to offer for a slicer, when it is chosen on
    the Settings page: the path this slicer was last saved with (if
    the file is still there), else what detection finds, else "".

    Every save records slicer -> path under "slicer_exes", so
    switching PrusaSlicer -> Creality Print -> PrusaSlicer brings each
    slicer's own path back instead of leaving the other one in the
    field (Edis, 2026-09-09: "it still has the prusa location placed
    and I need manually to type the address in again").
    """
    remembered = (config.get("slicer_exes") or {}).get(slicer_id, "")
    if remembered and Path(remembered).is_file():
        return remembered
    if config.get("slicer") == slicer_id:
        current = config.get("slicer_exe", "")
        if current and Path(current).is_file():
            return current
    return (detect() if detect else None) or ""


def remember_exe(config, slicer_id, exe):
    """Record slicer -> program path (see exe_for)."""
    table = dict(config.get("slicer_exes") or {})
    table[slicer_id] = exe
    config["slicer_exes"] = table


def remember_recent(config, path):
    """Put a project path at the top of the recent list (max 8 entries)."""
    path = str(path)
    recents = [p for p in config.get("recent", []) if p != path]
    recents.insert(0, path)
    config["recent"] = recents[:8]
    save(config)
