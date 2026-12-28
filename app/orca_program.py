"""orca_program.py - the OrcaSlicer program on this computer: what it is
called, where it is installed, where it keeps its settings, and which
versions Orca-Accessible-Wrapper has been checked against.

A version outside the checked ones is announced as a caution when a
project from it is opened, never refused: real breakage fails loudly in
the structural checks on every load and save, and a new OrcaSlicer that
kept its formats should not block anyone.
"""

import os
import shutil
import sys
from pathlib import Path

NAME = "OrcaSlicer"

if sys.platform == "win32":
    EXE_NAMES = ("orca-slicer.exe",)
    EXE_EXAMPLE = r"C:\Program Files\OrcaSlicer\orca-slicer.exe"
    CANDIDATES = [
        EXE_EXAMPLE,
        r"C:\Program Files (x86)\OrcaSlicer\orca-slicer.exe",
    ]
else:
    # "mise run setup:orca" unpacks into .tools (newest version first);
    # then the places a Linux package installs to.
    EXE_NAMES = ("orca-slicer", "OrcaSlicer")
    EXE_EXAMPLE = "/usr/bin/orca-slicer"
    _TOOLS = Path(__file__).resolve().parents[1] / ".tools" / "orca"
    CANDIDATES = [str(p) for p in sorted(
        _TOOLS.glob("*/squashfs-root/orca-slicer"), reverse=True)]
    CANDIDATES += [p for p in map(shutil.which, EXE_NAMES) if p]
    CANDIDATES += [EXE_EXAMPLE, "/opt/orca-slicer/orca-slicer"]

# "major.minor" series whose files have been checked by hand.
VERIFIED_SERIES = ("2.4", "2.5")
VERIFIED_TEXT = "OrcaSlicer 2.4 and 2.5"


def detect_exe():
    """The first standard install path that exists, or None."""
    for candidate in CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    return None


def config_folder():
    """OrcaSlicer's own settings folder, or None when it was never
    started: %APPDATA%\\OrcaSlicer on Windows, OrcaSlicer under
    $XDG_CONFIG_HOME or ~/.config on Linux."""
    base = os.environ.get("APPDATA")
    if not base:
        if sys.platform == "win32":
            return None
        base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    root = Path(base) / NAME
    return root if root.is_dir() else None


def series(application):
    """"OrcaSlicer-2.5.4" -> "2.5"; "" for another program's stamp."""
    text = (application or "").strip()
    if not text.startswith(NAME + "-"):
        return ""
    parts = text[len(NAME) + 1:].split(".")
    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
        return f"{int(parts[0])}.{int(parts[1])}"
    return ""


def unverified_note(application, what):
    """A caution when the version has not been checked, else None."""
    found = series(application)
    if not found or found in VERIFIED_SERIES:
        return None
    return (f"{what} comes from OrcaSlicer version {found}, which "
            "Orca-Accessible-Wrapper has not been verified against yet "
            f"(verified: {VERIFIED_TEXT}). Everything is still checked "
            "structurally on every save, but if a value looks wrong, stop "
            "and report it.")
