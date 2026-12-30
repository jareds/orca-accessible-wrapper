"""read_orca_choices.py - list the choices OrcaSlicer's dropdowns offer.

    python scripts/read_orca_choices.py

Run it after changing the OrcaSlicer version in install_orca_linux.py.
It downloads that version's PrintConfig.cpp from OrcaSlicer's source
code, where every setting is defined, and writes the settings with a
fixed list of values to app/orca_choices.json, with OrcaSlicer's own
names for them. The program makes dropdowns from that file, and
tests/test_orca_choices.py compares the ones with our own words with it,
so a choice that a new version adds is noticed.

A file downloaded before can be given instead:

    python scripts/read_orca_choices.py PrintConfig.cpp
"""

import json
import re
import sys
import urllib.request
from pathlib import Path

from install_orca_linux import VERSION

URL = ("https://raw.githubusercontent.com/OrcaSlicer/OrcaSlicer/"
       f"v{VERSION}/src/libslic3r/PrintConfig.cpp")
TARGET = Path(__file__).resolve().parents[1] / "app" / "orca_choices.json"

# "auto def_top_fill_pattern = def = this->add("top_surface_pattern", coEnum);"
ADD = re.compile(r'(?:auto\s+(\w+)\s*=\s*)?\w+\s*=\s*'
                 r'this->add(?:_nullable)?\(\s*"([^"]+)"\s*,\s*(\w+)\s*\)')
PUSH = r'->enum_%s\.(?:push_back|emplace_back)\(\s*(?:L\()?\s*"([^"]*)"'


def read(source):
    """{setting: {value: OrcaSlicer's name for it}}"""
    source = re.sub(r"^\s*//.*$", "", source, flags=re.M)
    maps = {name: re.findall(r'\{\s*"([^"]*)"\s*,', body)
            for name, body in re.findall(
                r"t_config_enum_values\s+s_keys_map_(\w+)\s*=?\s*\{(.*?)\n\};",
                source, re.S)}
    found, variables = {}, {}
    # Three settings of belt printers are defined by a helper of their own.
    helper = re.search(r"auto add_belt_remap = .*?enum_values\s*=\s*\{(.*?)\}"
                       r".*?enum_labels\s*=\s*\{(.*?)\};", source, re.S)
    for key in re.findall(r'\badd_belt_remap\(\s*"(\w+)"', source):
        found[key] = dict(zip(*(re.findall(r'"([^"]*)"', part)
                                for part in helper.groups())))
    adds = list(ADD.finditer(source))
    for add, following in zip(adds, adds[1:] + [None]):
        variable, key, kind = add.groups()
        if kind not in ("coEnum", "coEnums") or key in found:
            continue
        body = source[add.end():following.start() if following
                      else add.end() + 5000]
        values = re.findall(PUSH % "values", body)
        names = re.findall(PUSH % "labels", body)
        same = re.search(r"->enum_values\s*=\s*(\w+)->enum_values", body)
        if same:
            found[key] = dict(found[variables[same[1]]])
            continue
        if not values:
            named = re.search(r"ConfigOptionEnum<(\w+)>::get_enum_values"
                              r"|s_keys_map_(\w+)", body)
            values = maps.get(named and (named[1] or named[2]), [])
        if len(names) != len(values):
            names = values
        found[key] = dict(zip(values, names))
        if variable:
            variables[variable] = key
    return found


def main(argv):
    if argv:
        source = Path(argv[0]).read_text(encoding="utf-8")
    else:
        with urllib.request.urlopen(URL, timeout=60) as answer:
            source = answer.read().decode("utf-8")
    choices = read(source)
    if len(choices) < 40 or not all(choices.values()):
        empty = [key for key, values in choices.items() if not values]
        raise SystemExit(f"Only {len(choices)} settings with choices were "
                         f"understood (without any: {empty}). OrcaSlicer "
                         "writes them differently now; nothing was changed.")
    TARGET.write_text(json.dumps(
        {"version": VERSION, "choices": dict(sorted(choices.items()))},
        indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(choices)} settings with choices, OrcaSlicer {VERSION}: "
          f"{TARGET}")


if __name__ == "__main__":
    main(sys.argv[1:])
