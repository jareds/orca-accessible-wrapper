"""version.py - the one place Orca-Accessible-Wrapper's version number lives.

Read by the program itself (the home page and the diagnostics page
say it), by the PyInstaller build and by the installer script, so
the number on the download, in the window and in the Apps list can
never disagree.

A built program also knows the commit it was made from: packaging/build.py
puts build.json beside the modules. Development builds all have the same
version number, so a problem report needs the commit.
"""

import json
from pathlib import Path

VERSION = "0.1.0"


def build_words(path=Path(__file__).with_name("build.json")):
    """"development build of commit abc1234", "built from commit abc1234"
    for a release, or "" when run from the source code."""
    try:
        build = json.loads(path.read_text(encoding="utf-8"))
        commit = str(build["commit"])[:7]
    except (OSError, ValueError, KeyError, TypeError):
        return ""
    if not commit:
        return ""
    return ("development build of commit " if build.get("development")
            else "built from commit ") + commit


BUILD = build_words()
