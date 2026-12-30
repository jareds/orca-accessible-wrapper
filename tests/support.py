"""support.py - shared fixtures for the Orca-Accessible-Wrapper test suite.

Everything here keeps the tests HERMETIC:

- app modules are imported from the repository's app\\ folder,
- every file a test touches lives in a fresh temporary sandbox,
- a FAKE OrcaSlicer install (executable stub + miniature preset
  library) stands in for the real one, so no test depends on it being
  installed,
- Orca-Accessible-Wrapper's config path and %APPDATA% are pointed INTO the sandbox,
  so no test can ever read or write the user's real configuration or
  OrcaSlicer's own.

No test may launch a real program or touch the network beyond
127.0.0.1.
"""

import atexit
import json
import os
import shutil
import struct
import sys
import tempfile
import zlib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
APP_DIR = REPO_ROOT / "app"
TOOLS_DIR = REPO_ROOT / "tools"
TEST_PROJECT = (REPO_ROOT / "testdata"
                / "blind-benchy-test-project-saved-from-bambu-studio.3mf")
# A project built from OrcaSlicer's own presets (X1 Carbon), which the
# real OrcaSlicer slices; it refuses TEST_PROJECT as too new.
ORCA_PROJECT = (REPO_ROOT / "testdata"
                / "blind-benchy-x1c-built-by-accessslice-from-orcaslicer-"
                  "presets.3mf")

for d in (APP_DIR, TOOLS_DIR):
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))

# The WHOLE suite runs with %APPDATA% pointed into a throwaway folder
# from the first `import support` on, so no test - however it is
# written - can ever read or write the user's real BambuStudio.conf,
# Studio user presets, or Orca-Accessible-Wrapper diagnostics log. Tests that need
# a specific APPDATA fixture still override it themselves.
_GLOBAL_APPDATA = Path(tempfile.mkdtemp(prefix="orca-accessible-wrapper-appdata-"))
os.environ["APPDATA"] = str(_GLOBAL_APPDATA)
atexit.register(shutil.rmtree, _GLOBAL_APPDATA, ignore_errors=True)


def make_sandbox():
    """A fresh temp folder the caller must remove (or use SandboxCase)."""
    return Path(tempfile.mkdtemp(prefix="orca-accessible-wrapper-test-"))


def copy_test_project(sandbox, name="blind-benchy.3mf"):
    """A private copy of the committed test project inside the sandbox."""
    target = sandbox / name
    shutil.copy2(TEST_PROJECT, target)
    return target


def ProjectSession(path, slicer_exe=None):  # noqa: N802 - reads as one
    """A project opened the way the program opens it."""
    import slicer_project
    return slicer_project.ProjectSession(path, slicer_exe=slicer_exe)


# ---------------------------------------------------- fake OrcaSlicer 2.4

# A miniature but structurally faithful profile library: presets with
# inheritance, instantiation flags, and per-scope folders. The preset
# names mirror the ones in the committed test project so remapping and
# filtering behave as they do against a real install.

_FAKE_LIBRARY = {
    "machine": {
        "fdm_machine_common": {
            "instantiation": "false",
            "machine_max_speed_x": "500",
            "printable_area": ["0x0", "330x0", "330x320", "0x320"],
        },
        "Bambu Lab H2C 0.4 nozzle": {
            "instantiation": "true", "inherits": "fdm_machine_common",
            "nozzle_diameter": ["0.4"],
        },
        "Bambu Lab X1 Carbon 0.4 nozzle": {
            "instantiation": "true", "inherits": "fdm_machine_common",
            "nozzle_diameter": ["0.4"],
        },
    },
    "process": {
        "fdm_process_common": {
            "instantiation": "false",
            "wall_loops": "2", "sparse_infill_density": "15%",
            "enable_support": "0",
        },
        "0.20mm Standard @BBL H2C": {
            "instantiation": "true", "inherits": "fdm_process_common",
            "compatible_printers": ["Bambu Lab H2C 0.4 nozzle"],
        },
        "0.20mm Standard @BBL X1C": {
            "instantiation": "true", "inherits": "fdm_process_common",
            "compatible_printers": ["Bambu Lab X1 Carbon 0.4 nozzle"],
        },
        "Test Strength @BBL H2C": {
            "instantiation": "true", "inherits": "fdm_process_common",
            "wall_loops": "6", "sparse_infill_density": "25%",
            "compatible_printers": ["Bambu Lab H2C 0.4 nozzle"],
        },
    },
    "filament": {
        "fdm_filament_pla": {
            "instantiation": "false",
            "nozzle_temperature": ["220"], "fan_max_speed": ["100"],
        },
        "Bambu PLA Matte @BBL H2C": {
            "instantiation": "true", "inherits": "fdm_filament_pla",
            "compatible_printers": ["Bambu Lab H2C 0.4 nozzle"],
            "nozzle_temperature": ["230"],
        },
        "Bambu PLA Matte @BBL X1C": {
            "instantiation": "true", "inherits": "fdm_filament_pla",
            "compatible_printers": ["Bambu Lab X1 Carbon 0.4 nozzle"],
        },
    },
}


def add_empty_plate(project_path, new_plate_id="2"):
    """Give a project copy a second, empty build plate.

    Duplicates the first plate's block in model_settings.config with a
    new plater_id and its model_instance entries stripped - the shape
    Studio produces for a freshly added plate.
    """
    import re
    import edit_bambu_3mf as engine
    entries = engine.load_entries(project_path)
    ms = entries[engine.MODEL_SETTINGS_ENTRY].decode("utf-8")
    m = re.search(r"[ \t]*<plate>.*?</plate>", ms, re.S)
    copy = re.sub(r'(key="plater_id" value=")[^"]*(")',
                  rf"\g<1>{new_plate_id}\g<2>", m.group(0))
    copy = re.sub(r"[ \t]*<model_instance>.*?</model_instance>\n?", "",
                  copy, flags=re.S)
    ms = ms[:m.end()] + "\n" + copy + ms[m.end():]
    entries[engine.MODEL_SETTINGS_ENTRY] = ms.encode("utf-8")
    engine.save_entries(project_path, entries)


# ---------------------------------------------------- fake engine CLI

# The fake engine mirrors the real contract: success = exit 0 plus a
# .gcode.3mf whose Metadata/slice_info.config carries the numbers;
# failure = a non-zero exit, with the reason in result.json or as the
# last meaningful line it printed.

_FAKE_ORCA_ENGINE_SCRIPT = r'''
import sys, time, zipfile

out_name, behaviour = sys.argv[1], sys.argv[2]
if behaviour == "hang":
    time.sleep(600)
    sys.exit(0)
if behaviour == "fail":
    print("[2026-09-01 13:27:25.991761] [0x00005004] [error]   "
          "plate 1: Nothing to be sliced, Either the print is empty "
          "or no object is fully inside the print volume before "
          "apply.")
    print("")
    print("Slic3r::CLI::run found error, exit")
    sys.exit(127)
if behaviour == "crash":
    sys.exit(139)
if behaviour == "warn":
    # The log file of OrcaSlicer 2.5.4, with the lines around the warnings.
    with open("orcaslicer-log.txt", "w") as f:
        f.write("cli mode, Current OrcaSlicer Version 2.5.4\n"
                "got warnings: The bed is <too> warm.\n"
                "plate 1: found NON_CRITICAL slicing warnings: It seems "
                "object tee.stl has a floating cantilever.\n"
                "OpenGL context unavailable; skip thumbnail generating\n")
if behaviour == "refuse":
    # OrcaSlicer 2.5.4 given a project of a newer Bambu Studio.
    with open("result.json", "w") as f:
        f.write('{"return_code": -24, "error_string": '
                '"Unsupported 3MF version."}')
    print("run found error, return -24, exit...")
    sys.exit(232)
with zipfile.ZipFile(out_name, "w") as z:
    z.writestr("Metadata/slice_info.config", """<?xml version="1.0" encoding="UTF-8"?>
<config>
  <plate>
    <metadata key="index" value="1"/>
    <metadata key="prediction" value="10111"/>
    <metadata key="weight" value="132.52"/>
    <metadata key="outside" value="false"/>
    <metadata key="support_used" value="false"/>
    <object identify_id="77" name="Dodecagon plant cover.stl" skipped="false" />
    <filament id="1" tray_info_idx="01001" type="PLA" color="#56DF3D" used_m="44.43" used_g="132.52" />
  </plate>
</config>""")
    z.writestr("Metadata/plate_1.gcode", "G28\n")
print("[2026-09-01 13:22:12.664577] [0x00001648] [error]   "
      "Slic3r::Print::export_gcode end")
sys.exit(0)
'''


def make_fake_orca_engine(sandbox):
    """Write the fake engine script; returns its path.

    Use with a patched orca_engine.build_command, e.g.:
        orca_engine.build_command = \
            lambda exe, project, plate, out: \
                [sys.executable, str(script), out, "success"]
    """
    script = Path(sandbox) / "fake_orca_engine.py"
    script.write_text(_FAKE_ORCA_ENGINE_SCRIPT, encoding="utf-8")
    return script



def add_duplicate_object(project_path, new_id="102",
                         new_name="second-model.stl"):
    """Duplicate the project's first object under a new id and name.

    Produces the two-object shape the new-job merge creates (donor
    object + added model) without needing the real CLI. The duplicate
    shares the original's mesh file, which the app's parser accepts.
    Returns the ORIGINAL object's id (the one a new-job would remove).
    """
    import re
    import edit_bambu_3mf as engine
    entries = engine.load_entries(project_path)

    model = entries[engine.MODEL_ENTRY].decode("utf-8")
    obj = re.search(r"[ \t]*<object id=\"(\d+)\"[^>]*>.*?</object>\n?",
                    model, re.S)
    orig_id = obj.group(1)
    copy = obj.group(0).replace(f'id="{orig_id}"', f'id="{new_id}"', 1)
    model = model[:obj.end()] + copy + model[obj.end():]
    item = re.search(r"[ \t]*<item objectid=\"" + re.escape(orig_id)
                     + r"\"[^>]*/>\n?", model)
    copy = item.group(0).replace(f'objectid="{orig_id}"',
                                 f'objectid="{new_id}"')
    model = model[:item.end()] + copy + model[item.end():]
    entries[engine.MODEL_ENTRY] = model.encode("utf-8")

    ms = entries[engine.MODEL_SETTINGS_ENTRY].decode("utf-8")
    block = re.search(r"[ \t]*<object id=\"" + re.escape(orig_id)
                      + r"\"[^>]*>.*?</object>\n?", ms, re.S)
    copy = re.sub(r'<object id="' + re.escape(orig_id) + '"',
                  f'<object id="{new_id}"', block.group(0), count=1)
    copy = re.sub(r'(key="name" value=")[^"]*(")',
                  rf"\g<1>{new_name}\g<2>", copy)
    ms = ms[:block.end()] + copy + ms[block.end():]
    inst = re.search(r"[ \t]*<model_instance>.*?</model_instance>\n?",
                     ms, re.S)
    copy = inst.group(0).replace(f'key="object_id" value="{orig_id}"',
                                 f'key="object_id" value="{new_id}"')
    copy = re.sub(r'(key="identify_id" value=")[^"]*(")',
                  r"\g<1>463\g<2>", copy)
    ms = ms[:inst.end()] + copy + ms[inst.end():]
    entries[engine.MODEL_SETTINGS_ENTRY] = ms.encode("utf-8")

    engine.save_entries(project_path, entries)
    return orig_id


def drop_membership(project_path, objectid):
    """Strip one object's model_instance record, leaving it on no
    plate - the shape the engine's merge writes for a centred model
    that nearly fills the plate (a user's phone case, 2026-11)."""
    import re
    import edit_bambu_3mf as engine
    entries = engine.load_entries(project_path)
    ms = entries[engine.MODEL_SETTINGS_ENTRY].decode("utf-8")
    ms = re.sub(r'[ \t]*<model_instance>\s*<metadata key="object_id" '
                r'value="' + re.escape(str(objectid))
                + r'"/>.*?</model_instance>\n?', "", ms, flags=re.S)
    entries[engine.MODEL_SETTINGS_ENTRY] = ms.encode("utf-8")
    engine.save_entries(project_path, entries)


def rename_object(project_path, objectid, new_name):
    """Give one object (not its parts) a new name in model_settings."""
    import re
    import edit_bambu_3mf as engine
    entries = engine.load_entries(project_path)
    ms = entries[engine.MODEL_SETTINGS_ENTRY].decode("utf-8")
    ms = re.sub(r'(<object id="' + re.escape(str(objectid))
                + r'">\s*<metadata key="name" value=")[^"]*(")',
                lambda m: m.group(1) + new_name + m.group(2), ms, count=1)
    entries[engine.MODEL_SETTINGS_ENTRY] = ms.encode("utf-8")
    engine.save_entries(project_path, entries)


# A stand-in for the engine's merge-export (newjob.build_merge_command
# is patched to run it): copies a prepared "merged" fixture into place
# and writes result.json, honouring the real contract.

_FAKE_MERGE_SCRIPT = r'''
import json, shutil, sys

fixture, out_name, behaviour = sys.argv[1], sys.argv[2], sys.argv[3]
if behaviour == "fail":
    json.dump({"return_code": -3,
               "error_string": "The input files to the slicer are "
                               "not found."},
              open("result.json", "w"))
    sys.exit(0)
# A crash like Studio's 0xC0000409: no result.json, no project. "crash"
# always, "crash-once" only on the first run in this folder.
if behaviour == "crash":
    sys.exit(3)
if behaviour == "crash-once":
    import os
    if not os.path.exists("crashed-once"):
        open("crashed-once", "w").close()
        sys.exit(3)
shutil.copy2(fixture, out_name)
# OrcaSlicer 2.5.4's command line: the project, exit code 0, and NO
# result.json (measured 2026-12-22).
if behaviour == "orca":
    sys.exit(0)
json.dump({"return_code": 0, "error_string": "Success."},
          open("result.json", "w"))
'''


def make_fake_merge(sandbox):
    """Write the fake merge script; returns its path."""
    script = Path(sandbox) / "fake_merge.py"
    script.write_text(_FAKE_MERGE_SCRIPT, encoding="utf-8")
    return script


def write_stl(vertices, triangles, path):
    """A minimal binary STL from a parsed mesh (for integration tests)."""
    import struct
    with open(path, "wb") as f:
        f.write(b"\0" * 80)
        f.write(struct.pack("<I", len(triangles)))
        for a, b, c in triangles:
            f.write(struct.pack("<3f", 0.0, 0.0, 0.0))
            for idx in (a, b, c):
                f.write(struct.pack("<3f", *vertices[idx]))
            f.write(struct.pack("<H", 0))
    return path


# A stand-in for the engine's project export: copies a ready-made file to
# the output name.
_FAKE_EXPORT_SCRIPT = """
import shutil, sys
shutil.copyfile(sys.argv[2], sys.argv[1])
"""


def make_fake_export(sandbox):
    """Write the script; run it as [python, script, out_name, fixture]."""
    script = Path(sandbox) / "fake_export.py"
    script.write_text(_FAKE_EXPORT_SCRIPT, encoding="utf-8")
    return script


def make_fake_orca(sandbox):
    """A stub OrcaSlicer program with the mini Bambu library under
    resources\\profiles\\BBL plus a second maker (Custom) whose printer
    has no presets of its own, and Orca's config folder under
    sandbox\\AppData with one user preset. Point
    %APPDATA% at sandbox\\AppData."""
    root = Path(sandbox) / "FakeOrcaSlicer"
    exe = root / ("orca-slicer.exe" if sys.platform == "win32"
                  else "orca-slicer")
    root.mkdir(parents=True, exist_ok=True)
    exe.write_bytes(b"")
    profiles_dir = root / "resources" / "profiles"
    for scope, presets in _FAKE_LIBRARY.items():
        folder = profiles_dir / "BBL" / scope
        folder.mkdir(parents=True, exist_ok=True)
        for name, data in presets.items():
            (folder / f"{name}.json").write_text(
                json.dumps(data, indent=2), encoding="utf-8")
    custom = profiles_dir / "Custom" / "machine"
    custom.mkdir(parents=True, exist_ok=True)
    (custom / "My Custom Printer 0.4 nozzle.json").write_text(json.dumps({
        "instantiation": "true", "nozzle_diameter": ["0.4"],
        "printable_area": ["0x0", "220x0", "220x220", "0x220"]}),
        encoding="utf-8")
    appdata = Path(sandbox) / "AppData" / "OrcaSlicer"
    (appdata / "system" / "BBL").mkdir(parents=True, exist_ok=True)
    user = appdata / "user" / "default"
    for scope in ("machine", "process", "filament"):
        (user / scope).mkdir(parents=True, exist_ok=True)
    (user / "process" / "My Orca draft.json").write_text(json.dumps({
        "name": "My Orca draft", "type": "process", "from": "User",
        "inherits": "0.20mm Standard @BBL X1C", "wall_loops": "5"}),
        encoding="utf-8")
    return exe


# ------------------------------------- OrcaSlicer 2.5's packed presets

# Option types as OrcaSlicer's Config.hpp numbers them (orca_opc.py).
OPC_FLOAT, OPC_INT, OPC_STRING, OPC_PERCENT, OPC_FLOAT_OR_PERCENT = 1, 2, 3, 4, 5
OPC_POINT, OPC_POINT3, OPC_BOOL, OPC_ENUM = 6, 7, 8, 9
OPC_VECTOR = 0x4000
OPC_NIL = object()          # a nullable list's empty slot


def _opc_str(text):
    raw = text.encode("utf-8")
    return struct.pack("<Q", len(raw)) + raw


def _opc_strs(items):
    return struct.pack("<Q", len(items)) + b"".join(_opc_str(s) for s in items)


def _opc_scalar(base, value):
    nan = float("nan")
    if base == OPC_FLOAT or base == OPC_PERCENT:
        return struct.pack("<d", nan if value is OPC_NIL else value)
    if base == OPC_FLOAT_OR_PERCENT:      # (number, is_percent)
        if value is OPC_NIL:
            return struct.pack("<d?", nan, False)
        return struct.pack("<d?", value[0], value[1])
    if base == OPC_INT:
        return struct.pack("<i", 0x7FFFFFFF if value is OPC_NIL else value)
    if base == OPC_STRING:
        return _opc_str(value)
    if base == OPC_BOOL:
        return bytes([0xFF if value is OPC_NIL else int(bool(value))])
    if base == OPC_POINT:
        return struct.pack("<dd", *value)
    if base == OPC_POINT3:
        return struct.pack("<ddd", *value)
    raise ValueError(base)


def _opc_value(kind, value, enum_names):
    base = kind & ~OPC_VECTOR
    if base == OPC_ENUM:
        values = value if kind & OPC_VECTOR else [value]
        out = struct.pack("<I", len(values))
        for v in values:
            if v is OPC_NIL:
                out += struct.pack("<Hi", 0, 0x7FFFFFFF)
            elif isinstance(v, int):          # an unnamed raw value
                out += struct.pack("<Hi", 0, v)
            else:
                out += struct.pack("<H", enum_names.index(v))
        return out
    if kind == OPC_VECTOR | OPC_POINT:        # raw size_t, then doubles
        return struct.pack("<Q", len(value)) + b"".join(
            struct.pack("<dd", *p) for p in value)
    if kind & OPC_VECTOR:
        return struct.pack("<Q", len(value)) + b"".join(
            _opc_scalar(base, v) for v in value)
    return _opc_scalar(base, value)


def opc_bytes(vendor, presets, options, version="2.5.0.1", models=(),
              format_version=2):
    """A .opc file as OrcaSlicer 2.5 writes it (PresetCacheFormat v2).

    presets: {scope: {name: {"values": {key: value}, "inherits": "",
    "includes": [], "instantiation": "true", ...}}} for the scopes
    "process", "filament", "machine". options: {key: type} - every key
    the presets use, typed with the OPC_* numbers. Values are Python
    values (floats, ints, strings, (x, y) points, (number, is_percent)
    pairs, enum names, OPC_NIL), lists for list types. models: printer
    model names for the vendor map.
    """
    keys = list(options)
    enum_names = [""]
    for scope_presets in presets.values():
        for preset in scope_presets.values():
            for key, value in preset.get("values", {}).items():
                if options[key] & ~OPC_VECTOR == OPC_ENUM:
                    for v in (value if isinstance(value, list) else [value]):
                        if isinstance(v, str) and v not in enum_names:
                            enum_names.append(v)
    body = struct.pack("<I", format_version) + _opc_str(vendor) + \
        _opc_str(version)
    body += _opc_strs(keys)
    body += struct.pack("<Q", len(keys)) + b"".join(
        struct.pack("<H", options[k]) for k in keys)
    body += _opc_strs(enum_names)
    # Vendor map: one VendorProfile with its printer models.
    body += struct.pack("<Q", 1) + _opc_str(vendor)
    body += _opc_str(vendor) + _opc_str(vendor) + _opc_str("2.5.0") + \
        _opc_str("") + _opc_str("")
    body += struct.pack("<Q", len(models))
    for model in models:
        body += _opc_str(model) + _opc_str(model) + _opc_str("") + b"\x00"
        body += _opc_str("family") + _opc_strs(["0.4"])  # variants
        body += _opc_strs([]) + _opc_strs([])
        body += b"".join(_opc_str("") for _ in range(9))
    body += _opc_strs([]) + _opc_strs([])
    for scope in ("process", "filament", "machine"):
        table = presets.get(scope, {})
        body += struct.pack("<I", len(table))
        for name, preset in table.items():
            values = preset.get("values", {})
            body += _opc_str(name) + _opc_str(f"{scope}/{name}.json")
            body += struct.pack("<I", len(values))
            for key, value in values.items():
                body += struct.pack("<H", keys.index(key))
                body += _opc_value(options[key], value, enum_names)
            body += _opc_str(preset.get("inherits", ""))
            body += _opc_strs(preset.get("includes", []))
            body += _opc_str(preset.get("description", ""))
            body += _opc_str(preset.get("instantiation", "true"))
            body += _opc_str(preset.get("setting_id", ""))
            body += _opc_str(preset.get("filament_id", ""))
            body += _opc_strs(preset.get("renamed_from", []))
    body += struct.pack("<Q", 0)                  # parse_errors

    header = b"ZCRO" + struct.pack("<IQI", format_version, len(body),
                                   zlib.crc32(body) & 0xFFFFFFFF)
    return header + body


# The mini Bambu library of _FAKE_LIBRARY's shape, packed the way
# OrcaSlicer 2.5 ships it - plus what 2.5 brought: "includes" (G-code
# templates), an A1 mini whose defaults must not be confused with the
# A1's, and a vendor-neutral filament library other presets build on.
_FAKE_OPC_OPTIONS = {
    "layer_height": OPC_FLOAT, "wall_loops": OPC_INT,
    "sparse_infill_density": OPC_PERCENT,
    "printable_area": OPC_VECTOR | OPC_POINT,
    "printable_height": OPC_FLOAT,
    "nozzle_diameter": OPC_VECTOR | OPC_FLOAT,
    "nozzle_temperature": OPC_VECTOR | OPC_INT,
    "machine_start_gcode": OPC_STRING,
    "compatible_printers": OPC_VECTOR | OPC_STRING,
    "printer_model": OPC_STRING, "printer_variant": OPC_STRING,
    "default_print_profile": OPC_STRING,
    "default_filament_profile": OPC_VECTOR | OPC_STRING,
    "filament_type": OPC_VECTOR | OPC_STRING,
    "filament_z_hop_types": OPC_VECTOR | OPC_ENUM,
}

A1M = "Bambu Lab A1 mini 0.4 nozzle"
A1 = "Bambu Lab A1 0.4 nozzle"

_FAKE_OPC_BBL = {
    "machine": {
        "fdm_bbl_common": {"instantiation": "false", "values": {
            "nozzle_diameter": [0.4], "printable_height": 250.0}},
        "A1 mini start gcode": {"instantiation": "false", "values": {
            "machine_start_gcode": "G28 ; A1 mini"}},
        A1M: {"inherits": "fdm_bbl_common",
              "includes": ["A1 mini start gcode"], "values": {
                  "printable_area": [(0, 0), (180, 0), (180, 180), (0, 180)],
                  "printable_height": 180.0,
                  "printer_model": "Bambu Lab A1 mini",
                  "printer_variant": "0.4",
                  "default_print_profile": "0.20mm Standard @BBL A1M",
                  "default_filament_profile": ["Bambu PLA Basic @BBL A1M"]}},
        A1: {"inherits": "fdm_bbl_common", "values": {
            "printable_area": [(0, 0), (256, 0), (256, 256), (0, 256)],
            "printer_model": "Bambu Lab A1", "printer_variant": "0.4",
            "default_print_profile": "0.20mm Standard @BBL A1",
            "default_filament_profile": ["Bambu PLA Basic @BBL A1"]}},
    },
    "process": {
        "fdm_process_common": {"instantiation": "false", "values": {
            "layer_height": 0.2, "wall_loops": 2,
            "sparse_infill_density": 15.0}},
        # Sorted first: a name match alone would pick this for the mini.
        "0.20mm Standard @BBL A1": {"inherits": "fdm_process_common",
                                    "values": {"compatible_printers": [A1]}},
        "0.20mm Standard @BBL A1M": {"inherits": "fdm_process_common",
                                     "values": {"compatible_printers": [A1M]}},
        "0.12mm Fine @BBL A1M": {"inherits": "fdm_process_common",
                                 "values": {"layer_height": 0.12,
                                            "compatible_printers": [A1M]}},
    },
    "filament": {
        "Bambu PLA Basic @BBL A1M": {"inherits": "Generic PLA @System",
                                     "values": {"compatible_printers": [A1M],
                                                "nozzle_temperature": [220]}},
        "Bambu PLA Basic @BBL A1": {"inherits": "Generic PLA @System",
                                    "values": {"compatible_printers": [A1]}},
    },
}

_FAKE_OPC_LIBRARY = {
    "filament": {
        "fdm_filament_common": {"instantiation": "false", "values": {
            "filament_type": ["PLA"], "nozzle_temperature": [210],
            "filament_z_hop_types": [OPC_NIL]}},
        "Generic PLA @System": {"inherits": "fdm_filament_common",
                                "values": {}},
    },
}


def make_fake_orca25(sandbox):
    """A stub OrcaSlicer 2.5 install: resources\\profiles holds BBL.opc
    and OrcaFilamentLibrary.opc, next to a BBL folder with only a
    cover picture and filament\\ lookup tables (no presets) - the
    layout 2.5.4 has. The config folder under sandbox\\AppData has the
    same two files installed under system\\ and one user preset that
    builds on the packed library. Point %APPDATA% at sandbox\\AppData."""
    root = Path(sandbox) / "FakeOrcaSlicer25"
    exe = root / "orca-slicer.exe"
    root.mkdir(parents=True, exist_ok=True)
    exe.write_bytes(b"")
    shipped = root / "resources" / "profiles"
    (shipped / "BBL" / "filament").mkdir(parents=True, exist_ok=True)
    (shipped / "BBL" / "Bambu Lab A1 mini_cover.png").write_bytes(b"")
    (shipped / "BBL" / "filament" / "filament_name_map.json").write_text(
        "{}", encoding="utf-8")
    system = Path(sandbox) / "AppData" / "OrcaSlicer" / "system"
    system.mkdir(parents=True, exist_ok=True)
    for vendor, library in (("BBL", _FAKE_OPC_BBL),
                            ("OrcaFilamentLibrary", _FAKE_OPC_LIBRARY)):
        data = opc_bytes(vendor, library, _FAKE_OPC_OPTIONS,
                         models=["Bambu Lab A1 mini"] if vendor == "BBL"
                         else ())
        (shipped / f"{vendor}.opc").write_bytes(data)
        (system / f"{vendor}.opc").write_bytes(data)
    user = Path(sandbox) / "AppData" / "OrcaSlicer" / "user" / "default"
    for scope in ("machine", "process", "filament"):
        (user / scope).mkdir(parents=True, exist_ok=True)
    (user / "process" / "My A1 mini draft.json").write_text(json.dumps({
        "name": "My A1 mini draft", "type": "process", "from": "User",
        "inherits": "0.20mm Standard @BBL A1M", "wall_loops": "5"}),
        encoding="utf-8")
    return exe


def real_orca_exe():
    """OrcaSlicer where the app itself finds it, or None."""
    import orca_program
    path = orca_program.detect_exe()
    return Path(path) if path else None
