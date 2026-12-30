"""config_store.py - Orca-Accessible-Wrapper's saved configuration.

What lives here: where OrcaSlicer's program is, which folder holds the
projects, the user's printers, the filaments they have used, the list
of recently opened projects, and Bambuddy's address and API key. Stored as
one small JSON file in the user's AppData folder so it survives between
runs and never touches the internet.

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

def load():
    """Return the saved config as a dict, or {} if none exists yet."""
    try:
        config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return config if isinstance(config, dict) else {}


def save(config):
    """Write the config dict to disk, creating the folder if needed.

    It can hold an API key, so other users of the computer may not read
    it. (On Windows the AppData folder sees to that.)"""
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(config, indent=2, ensure_ascii=False)
    with open(CONFIG_PATH, "w", encoding="utf-8",
              opener=lambda path, flags: os.open(path, flags, 0o600)) as f:
        if os.name != "nt":
            # A file from an earlier version is open to everyone.
            try:
                os.chmod(CONFIG_PATH, 0o600)
            except OSError:
                pass  # someone else's file: keep the settings working
        f.write(text)


def is_complete(config):
    """True when setup has answered both first-run questions."""
    return bool(config.get("slicer_exe") and config.get("projects_dir"))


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


def remember_recent(config, path):
    """Put a project path at the top of the recent list (max 8 entries)."""
    path = str(path)
    recents = [p for p in config.get("recent", []) if p != path]
    recents.insert(0, path)
    config["recent"] = recents[:8]
    save(config)


def add_names(config, key, names):
    """Add names to one of the user's own lists - "printers" or
    "filaments" - and save. Returns True when something was new."""
    mine = list(config.get(key) or [])
    new = [n for n in dict.fromkeys(names) if n and n not in mine]
    if new:
        config[key] = mine + new
        save(config)
    return bool(new)
