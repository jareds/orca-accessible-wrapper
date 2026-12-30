"""read_orca_tabs.py - list on which tab OrcaSlicer shows each print setting.

    python scripts/read_orca_tabs.py

Run it after changing the OrcaSlicer version in install_orca_linux.py.
It downloads that version's Tab.cpp from OrcaSlicer's source code, where
its settings window is put together, and writes the tabs, their groups
and the settings in them to app/orca_tabs.json, in OrcaSlicer's order.
The program lists the settings on its own tabs from that file.

A file downloaded before can be given instead:

    python scripts/read_orca_tabs.py Tab.cpp
"""

import json
import re
import sys
import urllib.request
from pathlib import Path

from install_orca_linux import VERSION

URL = ("https://raw.githubusercontent.com/OrcaSlicer/OrcaSlicer/"
       f"v{VERSION}/src/slic3r/GUI/Tab.cpp")
TARGET = Path(__file__).resolve().parents[1] / "app" / "orca_tabs.json"

STEP = re.compile(r'add_options_page\(\s*L\("(?P<tab>[^"]+)"\)'
                  r'|new_optgroup\(\s*L\("(?P<group>[^"]+)"\)'
                  r'|(?:append_single_option_line|get_option)'
                  r'\(\s*"(?P<key>\w+)"')


def read(source):
    """{tab: {group: [setting, ...]}} of the print settings window"""
    body = re.search(r"^void TabPrint::build\(\)\n\{(.*?)^\}", source,
                     re.S | re.M)
    if not body:
        return {}
    tabs, group, seen = {}, None, set()
    for step in STEP.finditer(re.sub(r"^\s*//.*$", "", body[1], flags=re.M)):
        if step["tab"]:
            tab, group = tabs.setdefault(step["tab"], {}), None
        elif step["group"]:
            group = tab.setdefault(step["group"], [])
        elif group is not None and step["key"] not in seen:
            seen.add(step["key"])
            group.append(step["key"])
    return {tab: {name: keys for name, keys in groups.items() if keys}
            for tab, groups in tabs.items()}


def main(argv):
    if argv:
        source = Path(argv[0]).read_text(encoding="utf-8")
    else:
        with urllib.request.urlopen(URL, timeout=60) as answer:
            source = answer.read().decode("utf-8")
    tabs = read(source)
    count = sum(len(keys) for groups in tabs.values()
                for keys in groups.values())
    if count < 250:
        raise SystemExit(f"Only {count} settings on {len(tabs)} tabs were "
                         "understood. OrcaSlicer writes them differently "
                         "now; nothing was changed.")
    TARGET.write_text(json.dumps({"version": VERSION, "tabs": tabs},
                                 indent=1, ensure_ascii=False) + "\n",
                      encoding="utf-8")
    print(f"{count} settings on {len(tabs)} tabs, OrcaSlicer {VERSION}: "
          f"{TARGET}")


if __name__ == "__main__":
    main(sys.argv[1:])
