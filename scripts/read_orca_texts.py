"""read_orca_texts.py - list OrcaSlicer's names and explanations.

    python scripts/read_orca_texts.py

Run it after changing the OrcaSlicer version in install_orca_linux.py.
It downloads that version's PrintConfig.cpp from OrcaSlicer's source
code, where every setting is defined, and writes OrcaSlicer's name,
explanation and unit of each setting to app/orca_texts.json. The program
shows them for the settings that have no text of our own.

A file downloaded before can be given instead:

    python scripts/read_orca_texts.py PrintConfig.cpp
"""

import json
import re
import sys
import urllib.request
from pathlib import Path

from install_orca_linux import VERSION

URL = ("https://raw.githubusercontent.com/OrcaSlicer/OrcaSlicer/"
       f"v{VERSION}/src/libslic3r/PrintConfig.cpp")
TARGET = Path(__file__).resolve().parents[1] / "app" / "orca_texts.json"

STRING = r'"(?:[^"\\]|\\.)*"'
# Strings are matched first, so that a // or /* inside one stays.
COMMENT = re.compile(STRING + r"|//[^\n]*|/\*.*?\*/", re.S)
ADD = re.compile(r'(?:->\s*add(?:_nullable)?|\badd_belt_remap)'
                 r'\(\s*"([^"]+)"\s*,')
FIELD = re.compile(r"def\w*\s*->\s*(label|full_label|tooltip|sidetext)\s*="
                   r"((?:\s|" + STRING + r"|[^;\"])*);")
ESCAPE = re.compile(r"\\(u[0-9a-fA-F]{4}|.)", re.S)


def _text(expression, first_only=False):
    """The C++ string literals of an expression as one text."""
    parts = re.findall(STRING, expression)
    if first_only:
        parts = parts[:1]
    return ESCAPE.sub(
        lambda m: {"n": "\n", "t": " "}.get(m[1])
        or (chr(int(m[1][1:], 16)) if len(m[1]) == 5 else m[1]),
        "".join(part[1:-1] for part in parts)).strip()


def _axes(source):
    """Write out the loop that defines the limits of each axis."""
    loop = re.search(r"for \(const AxisDefault &axis : axes\) \{\n(.*?)\n"
                     r"        \}\n", source, re.S)
    if not loop:
        return source
    copies = []
    for axis in "xyze":
        body = re.sub(r"\(boost::format\((" + STRING + r")\) % axis_upper\)"
                      r"\.str\(\)",
                      lambda m: m[1].replace("%1%", axis.upper()), loop[1])
        copies.append(body.replace('_" + axis.name', f'_{axis}"'))
    return source[:loop.start()] + "\n".join(copies) + source[loop.end():]


def read(source):
    """{setting: {"name", "help", "unit"}}, each only where there is one"""
    source = COMMENT.sub(lambda m: m[0] if m[0][0] == '"' else " ", source)
    overrides = re.search(
        r"filament_extruder_override_keys\s*=?\s*\{(.*?)\}", source, re.S)
    start = source.find("void PrintConfigDef::init_common_params()")
    end = source.find("void PrintConfigDef::init_sla_params()")
    source = _axes(source[max(start, 0):end if end > 0 else None])
    found = {}
    adds = list(ADD.finditer(source))
    for add, following in zip(adds, adds[1:] + [None]):
        key = add[1]
        if key in found:
            continue
        body = source[add.end():following.start() if following
                      else add.end() + 5000]
        texts = {}
        if "add_belt_remap" in add[0]:
            name, help_text = re.findall(
                r"L\(((?:\s|" + STRING + r")*)\)", body)[:2]
            texts = {"label": _text(name), "tooltip": _text(help_text)}
        else:
            for field, expression in FIELD.findall(body):
                texts.setdefault(field, _text(expression,
                                              field == "sidetext"))
        texts = {"name": texts.get("full_label") or texts.get("label"),
                 "help": texts.get("tooltip"), "unit": texts.get("sidetext")}
        found[key] = {k: v for k, v in texts.items() if v}
    for key in re.findall(r'"filament_(\w+)"',
                          overrides[1] if overrides else ""):
        if found.get(key):
            found.setdefault("filament_" + key, {"overrides": key})
    return {key: texts for key, texts in found.items() if texts}


def main(argv):
    if argv:
        source = Path(argv[0]).read_text(encoding="utf-8")
    else:
        with urllib.request.urlopen(URL, timeout=60) as answer:
            source = answer.read().decode("utf-8")
    texts = read(source)
    explained = sum("help" in t for t in texts.values())
    if explained < 500:
        raise SystemExit(f"Only {explained} explanations were understood. "
                         "OrcaSlicer writes them differently now; nothing "
                         "was changed.")
    TARGET.write_text(json.dumps(
        {"version": VERSION, "texts": dict(sorted(texts.items()))},
        indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(texts)} settings, {explained} explained, OrcaSlicer "
          f"{VERSION}: {TARGET}")


if __name__ == "__main__":
    main(sys.argv[1:])
