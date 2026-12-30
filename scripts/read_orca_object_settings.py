"""read_orca_object_settings.py - list what one object can have of its own.

    python scripts/read_orca_object_settings.py

Run it after changing the OrcaSlicer version in install_orca_linux.py.
It downloads that version's PrintConfig.hpp from OrcaSlicer's source
code, where the settings of an object and of the regions in it are
declared, and writes their names to app/orca_object_settings.json. The
program allows only those for a single object: OrcaSlicer reads any
other one from the project, whatever the object says.

A file downloaded before can be given instead:

    python scripts/read_orca_object_settings.py PrintConfig.hpp
"""

import json
import re
import sys
import urllib.request
from pathlib import Path

from install_orca_linux import VERSION

URL = ("https://raw.githubusercontent.com/OrcaSlicer/OrcaSlicer/"
       f"v{VERSION}/src/libslic3r/PrintConfig.hpp")
TARGET = (Path(__file__).resolve().parents[1] / "app"
          / "orca_object_settings.json")


def read(source):
    """The settings of PrintObjectConfig and PrintRegionConfig, sorted."""
    source = re.sub(r"//[^\n]*|/\*.*?\*/", "", source, flags=re.S)
    found = set()
    for name in ("PrintObjectConfig", "PrintRegionConfig"):
        body = re.search(r"PRINT_CONFIG_CLASS_DEFINE\(\s*" + name
                         + r"\s*,(.*?)(?=PRINT_CONFIG_CLASS_|\Z)",
                         source, re.S)
        if body:
            found.update(re.findall(r"\(\([^()]+,\s*(\w+)\s*\)\)", body[1]))
    return sorted(found)


def main(argv):
    if argv:
        source = Path(argv[0]).read_text(encoding="utf-8")
    else:
        with urllib.request.urlopen(URL, timeout=60) as answer:
            source = answer.read().decode("utf-8")
    settings = read(source)
    if len(settings) < 200 or not {"wall_loops", "enable_support"} <= set(
            settings):
        raise SystemExit(f"Only {len(settings)} settings were understood. "
                         "OrcaSlicer writes them differently now; nothing "
                         "was changed.")
    TARGET.write_text(json.dumps({"version": VERSION, "settings": settings},
                                 indent=1) + "\n", encoding="utf-8")
    print(f"{len(settings)} settings an object can have, OrcaSlicer "
          f"{VERSION}: {TARGET}")


if __name__ == "__main__":
    main(sys.argv[1:])
