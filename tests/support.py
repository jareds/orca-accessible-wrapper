"""support.py - shared fixtures for the Orca-Accessible-Wrapper test suite.

Everything here keeps the tests HERMETIC:

- app modules are imported from the repository's app\\ folder,
- every file a test touches lives in a fresh temporary sandbox,
- a FAKE Bambu Studio install (executable stub + miniature profile
  library) stands in for the real one, so no test depends on Bambu
  Studio being installed,
- Orca-Accessible-Wrapper's config path and %APPDATA% are pointed INTO the sandbox,
  so no test can ever read or write the user's real configuration or
  the real BambuStudio.conf.

No test may launch a real program or touch the network beyond
127.0.0.1.
"""

import atexit
import base64
import hashlib
import json
import os
import shutil
import socket
import struct
import sys
import tempfile
import threading
import urllib.parse
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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
    """A project opened the way the program opens it: as OrcaSlicer's."""
    import backends
    return backends.get_backend("orca").open_project(path,
                                                     slicer_exe=slicer_exe)


# ------------------------------------------------- fake Bambu Studio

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
        },
        "0.20mm Standard @BBL X1C": {
            "instantiation": "true", "inherits": "fdm_process_common",
        },
        "Test Strength @BBL H2C": {
            "instantiation": "true", "inherits": "fdm_process_common",
            "wall_loops": "6", "sparse_infill_density": "25%",
        },
    },
    "filament": {
        "fdm_filament_pla": {
            "instantiation": "false",
            "nozzle_temperature": ["220"], "fan_max_speed": ["100"],
        },
        "Bambu PLA Matte @BBL H2C": {
            "instantiation": "true", "inherits": "fdm_filament_pla",
            "nozzle_temperature": ["230"],
        },
        "Bambu PLA Matte @BBL X1C": {
            "instantiation": "true", "inherits": "fdm_filament_pla",
        },
    },
}


def make_fake_studio(sandbox):
    """A stub bambu-studio.exe with a mini profile library beside it.

    Returns the exe path (a plain empty file - tests never run it).
    """
    root = sandbox / "FakeBambuStudio"
    exe = root / "bambu-studio.exe"
    root.mkdir(parents=True, exist_ok=True)
    exe.write_bytes(b"")
    bbl = root / "resources" / "profiles" / "BBL"
    for scope, presets in _FAKE_LIBRARY.items():
        folder = bbl / scope
        folder.mkdir(parents=True, exist_ok=True)
        for name, data in presets.items():
            (folder / f"{name}.json").write_text(
                json.dumps(data, indent=2), encoding="utf-8")
    return exe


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

# A stand-in for the slicer's headless engine: a Python script the
# tests run instead of bambu-studio.exe (engine_driver.build_command is
# patched to invoke it). It mimics the REAL CLI contract probed
# 2026-08-31: result.json written into the working directory on
# success AND failure, the printable file only on success, stdout
# empty. Behaviours: success, fail (an off-plate error), silent (ends
# without writing result.json), hang (sleeps until killed - for
# cancel and timeout tests).

_FAKE_ENGINE_SCRIPT = r'''
import json, sys, time

out_name, behaviour = sys.argv[1], sys.argv[2]
if behaviour == "hang":
    time.sleep(600)
    sys.exit(0)
if behaviour == "silent":
    sys.exit(0)
if behaviour == "fail":
    json.dump({"return_code": -50,
               "error_string": "An object is laid over the boundary "
                               "of plate."},
              open("result.json", "w"))
    sys.exit(0)
json.dump({
    "return_code": 0, "error_string": "Success.",
    "layer_height": 0.2, "plate_index": 0,
    "sliced_plates": [{
        "id": 1,
        "total_predication": 10502.27,
        "feature_type_times": {"Outer wall": 1951.09,
                               "Support": 1498.63,
                               "Sparse infill": 53.07,
                               "Brim": 0.4},
        "filaments": [{"id": 2, "filament_id": "GFG02",
                       "total_used_g": 37.87}],
        "objects": [{"id": 5, "name": "blind-Benchy.stl",
                     "triangle_count": 94745}],
        "warning_message": "",
    }],
}, open("result.json", "w"))
open(out_name, "wb").write(b"PK fake gcode 3mf")
'''


def make_fake_engine(sandbox):
    """Write the fake engine script; returns its path.

    Use with a patched engine_driver.build_command, e.g.:
        engine_driver.build_command = lambda exe, project, plate, out: \
            [sys.executable, str(script), out, "success"]
    """
    script = Path(sandbox) / "fake_engine.py"
    script.write_text(_FAKE_ENGINE_SCRIPT, encoding="utf-8")
    return script


# ---------------------------------------------- fake Creality Print

# Mini Creality vendor library, same shapes as the real 7.2.2 install
# (verified 2026-09-01): vendor folder "Creality", preset names with
# "@Creality <model> <nozzle> nozzle" suffixes.

_FAKE_CREALITY_LIBRARY = {
    "machine": {
        "fdm_creality_common": {
            "instantiation": "false",
            "printable_area": ["0x0", "350x0", "350x350", "0x350"],
        },
        "Creality K2 Plus 0.4 nozzle": {
            "instantiation": "true", "inherits": "fdm_creality_common",
            "nozzle_diameter": ["0.4"],
        },
        "Creality Ender-3 V3 0.4 nozzle": {
            "instantiation": "true", "inherits": "fdm_creality_common",
            "nozzle_diameter": ["0.4"],
        },
    },
    "process": {
        "fdm_process_creality_common": {
            "instantiation": "false", "wall_loops": "2",
            "sparse_infill_density": "15%",
        },
        "0.20mm Standard @Creality K2 Plus 0.4 nozzle": {
            "instantiation": "true",
            "inherits": "fdm_process_creality_common",
        },
        "0.20mm Standard @Creality Ender-3 V3 0.4 nozzle": {
            "instantiation": "true",
            "inherits": "fdm_process_creality_common",
        },
    },
    "filament": {
        "fdm_filament_pla_creality": {
            "instantiation": "false",
            "nozzle_temperature": ["220"],
        },
        "Hyper PLA @Creality K2 Plus 0.4 nozzle": {
            "instantiation": "true",
            "inherits": "fdm_filament_pla_creality",
        },
        "Hyper PLA @Creality Ender-3 V3 0.4 nozzle": {
            "instantiation": "true",
            "inherits": "fdm_filament_pla_creality",
        },
    },
}


def make_fake_creality(sandbox):
    """A stub CrealityPrint.exe with a mini Creality vendor library."""
    root = sandbox / "FakeCrealityPrint"
    exe = root / "CrealityPrint.exe"
    root.mkdir(parents=True, exist_ok=True)
    exe.write_bytes(b"")
    vendor = root / "resources" / "profiles" / "Creality"
    for scope, presets in _FAKE_CREALITY_LIBRARY.items():
        folder = vendor / scope
        folder.mkdir(parents=True, exist_ok=True)
        for name, data in presets.items():
            (folder / f"{name}.json").write_text(
                json.dumps(data, indent=2), encoding="utf-8")
    return exe


# The fake OrcaSlicer engine mirrors the real contract, which older
# Creality Prints share: no result.json; success = exit 0 plus a .gcode.3mf
# whose Metadata/slice_info.config carries the numbers; failure =
# non-zero exit with the reason as the last meaningful stdout line.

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


# The fake Creality Print 7.3 engine (probed 2026-12-05): headless
# only with --cli, writes OUTDIR/plate_N.gcode and nothing else; the
# report's numbers are comments in the G-code. "refused" is an older
# Creality Print meeting --cli.

_FAKE_CREALITY_CLI_SCRIPT = r'''
import os, sys

out_dir, behaviour = sys.argv[1], sys.argv[2]
if behaviour == "refused":
    print("[2026-12-05 23:56:44.309373] [0x00003918] [error]   "
          "crealityprint_main start")
    print("Invalid option --cli")
    sys.exit(1)
if behaviour == "fail":
    print("plate 1: Nothing to be sliced, Either the print is empty")
    sys.exit(127)
os.makedirs(out_dir, exist_ok=True)
if behaviour == "silent":
    sys.exit(0)
LINES = [
    "; HEADER_BLOCK_START", "; total layer number: 3",
    "; HEADER_BLOCK_END",
    "EXCLUDE_OBJECT_DEFINE NAME=Dodecagon_plant_cover.stl_id_0_copy_0 "
    "CENTER=175,175",
    "EXCLUDE_OBJECT_DEFINE NAME=Dodecagon_plant_cover.stl_id_0_copy_1 "
    "CENTER=100,100",
    "G28", ";LAYER_CHANGE", ";Z:0.2", "G1 Z0.2",
    "; filament used [g] = 132.57, 4.25",
    "; estimated printing time (normal mode) = 2h 46m 2s",
]
with open(os.path.join(out_dir, "plate_1.gcode"), "w") as f:
    f.write(chr(10).join(LINES) + chr(10))
sys.exit(0)
'''


def make_fake_creality_cli_engine(sandbox):
    """Write the fake Creality Print 7.3 engine; returns its path. Use
    with a patched creality_engine.build_cli_command."""
    script = Path(sandbox) / "fake_creality_cli_engine.py"
    script.write_text(_FAKE_CREALITY_CLI_SCRIPT, encoding="utf-8")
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


# Where a real Bambu Studio would be; integration tests skip without it.
def real_studio_exe():
    import config_store
    return config_store.detect_bambu_exe()


# ------------------------------------------------ fake PrusaSlicer

# A miniature vendor bundle in PrusaSlicer's own INI shape: abstract
# "*common*" parents, multi-parent inheritance, the Core One with its
# defaults, and an XL that is NOT installed (so the installed-models
# filter has something to hide).
_FAKE_PRUSA_BUNDLE = """# Fake PrusaResearch bundle for the Orca-Accessible-Wrapper tests
[vendor]
name = Prusa Research

[printer_model:COREONE]
name = Prusa CORE One
variants = HF0.4; 0.4
technology = FFF

[printer_model:XL5IS]
name = Original Prusa XL - 5T
variants = 0.4
technology = FFF

[print:*common*]
layer_height = 0.2
perimeters = 2
fill_density = 15%
fill_pattern = grid
support_material = 0
support_material_threshold = 35
brim_type = no_brim
complete_objects = 0

[print:*speed*]
inherits = *common*
perimeter_speed = 200

[print:0.20mm SPEED @COREONE HF0.4]
inherits = *speed*
compatible_printers_condition = printer_model=="COREONE"
perimeters = 3

[print:0.20mm QUALITY @COREONE HF0.4]
inherits = *common*
layer_height = 0.15

[print:0.20mm SPEED @XL 0.4]
inherits = *speed*

[filament:*common*]
temperature = 215
first_layer_temperature = 220
bed_temperature = 60
first_layer_bed_temperature = 60
filament_type = PLA
filament_colour = #FF8000
extrusion_multiplier = 1

[filament:Prusament PLA @COREONE HF0.4]
inherits = *common*
temperature = 225

[filament:Generic PLA @COREONE]
inherits = *common*

[filament:Prusament PETG @COREONE HF0.4]
inherits = *common*
filament_type = PETG
temperature = 240

[filament:Prusament PLA @XL]
inherits = *common*

[printer:*common*]
bed_shape = 0x0,250x0,250x220,0x220
max_print_height = 270
nozzle_diameter = 0.4
binary_gcode = 1
gcode_flavor = marlin2
extruder_clearance_height = 33
extruder_clearance_radius = 75
retract_length = 0.7

[printer:Prusa CORE One HF0.4 nozzle]
inherits = *common*
printer_model = COREONE
printer_variant = HF0.4
default_print_profile = 0.20mm SPEED @COREONE HF0.4
default_filament_profile = "Prusament PLA @COREONE HF0.4"

[printer:Prusa CORE One 0.4 nozzle]
inherits = *common*
printer_model = COREONE
printer_variant = 0.4
default_print_profile = 0.20mm QUALITY @COREONE HF0.4
default_filament_profile = "Generic PLA @COREONE"

[printer:Original Prusa XL 0.4 nozzle]
inherits = *common*
printer_model = XL5IS
printer_variant = 0.4
bed_shape = 0x0,360x0,360x360,0x360
"""

_FAKE_PRUSA_INI = """# fake PrusaSlicer.ini
version = 2.9.6

[presets]
printer = Prusa CORE One HF0.4 nozzle

[vendor:PrusaResearch]
model:COREONE = HF0.4; 0.4
"""


def make_fake_prusa(sandbox):
    """A stub PrusaSlicer install plus a mini library under the
    sandbox's AppData (point %APPDATA% at sandbox/AppData). Returns
    the GUI exe path (the console exe sits beside it)."""
    root = Path(sandbox) / "FakePrusaSlicer"
    root.mkdir(parents=True, exist_ok=True)
    (root / "prusa-slicer-console.exe").write_bytes(b"")
    exe = root / "prusa-slicer.exe"
    exe.write_bytes(b"")
    appdata = Path(sandbox) / "AppData" / "PrusaSlicer"
    (appdata / "vendor").mkdir(parents=True, exist_ok=True)
    (appdata / "vendor" / "PrusaResearch.ini").write_text(
        _FAKE_PRUSA_BUNDLE, encoding="utf-8")
    (appdata / "PrusaSlicer.ini").write_text(_FAKE_PRUSA_INI,
                                             encoding="utf-8")
    for scope in ("print", "filament", "printer"):
        (appdata / scope).mkdir(exist_ok=True)
    (appdata / "print" / "My draft.ini").write_text(
        "# generated by PrusaSlicer 2.9.6\n"
        "inherits = 0.20mm SPEED @COREONE HF0.4\n"
        "layer_height = 0.3\n", encoding="utf-8")
    return exe


# The fake engine speaks PrusaSlicer's two contracts this app uses:
# --export-gcode (writes a tiny binary or ASCII G-code with real
# metadata blocks, or refuses like the real engine) and --export-3mf
# (copies a prepared model-only 3MF into place, as the real CLI does
# without ever writing the settings entry).
_FAKE_PRUSA_ENGINE_SCRIPT = r'''
import shutil, struct, sys, time, zlib

out_name, behaviour = sys.argv[1], sys.argv[2]
PRINTER = b"printer_model=COREONE\nobjects_info={\"objects\":[{\"name\":\"C:/models/blind-benchy.stl\",\"polygon\":[[1,1]]}]}\n"
PRINT = (b"filament used [mm]=9187.48\nfilament used [g]=27.40\n"
         b"total filament used [g]=27.40\n"
         b"estimated printing time (normal mode)=1h 35m 19s\n")

def block(btype, comp, data, params=b"\x00\x00"):
    payload = zlib.compress(data) if comp == 1 else data
    head = struct.pack("<HHI", btype, comp, len(data))
    if comp:
        head += struct.pack("<I", len(payload))
    return head + params + payload + struct.pack("<I", 0)

if behaviour == "export":
    shutil.copy(sys.argv[3], out_name)
    print("File exported to " + out_name)
    sys.exit(0)
if behaviour == "hang":
    time.sleep(600)
    sys.exit(0)
if behaviour == "fail":
    print("All objects are outside of the print volume.")
    sys.exit(1)
if behaviour == "crash":
    sys.exit(3)
for i in range(3):
    print(f"{30 * (i + 1)} => Slicing stage {i + 1}")
if behaviour == "ascii":
    with open(out_name, "wb") as f:
        f.write(b"; generated by PrusaSlicer 2.9.6\n"
                b"; printer_model = COREONE\n"
                b"; objects_info = {\"objects\":[{\"name\":\"blind-benchy.stl\"}]}\n"
                b"G28\nG1 X1\n"
                b"; filament used [g] = 27.40\n"
                b"; total filament used [g] = 27.40\n"
                b"; estimated printing time (normal mode) = 1h 35m 19s\n")
else:
    data = (b"GCDE" + struct.pack("<IH", 1, 1)
            + block(0, 0, b"Producer=PrusaSlicer 2.9.6\n")
            + block(3, 0, PRINTER)
            + block(4, 1, PRINT)
            + block(2, 1, b"layer_height=0.2\n")
            + block(1, 3, b"\x00" * 16, params=b"\x02\x00"))
    with open(out_name, "wb") as f:
        f.write(data)
print("Slicing result exported to " + out_name)
'''


def make_fake_prusa_engine(sandbox):
    """Write the fake PrusaSlicer engine script; returns its path.

    Use with patched builders, e.g.:
        prusa_engine.build_command = \
            lambda exe, project, plate, out: \
                [sys.executable, str(script), out, "success"]
        prusa_newjob.build_export_command = \
            lambda exe, models, out, centre: \
                [sys.executable, str(script), out, "export", fixture]
    """
    script = Path(sandbox) / "fake_prusa_engine.py"
    script.write_text(_FAKE_PRUSA_ENGINE_SCRIPT, encoding="utf-8")
    return script


def real_prusa_exe():
    """The real PrusaSlicer, or None (integration tests skip)."""
    path = Path(r"C:\Program Files\Prusa3D\PrusaSlicer\prusa-slicer.exe")
    return path if path.is_file() else None


# ------------------------------------ fake OrcaSlicer and Anycubic

def make_fake_orca(sandbox):
    """A stub OrcaSlicer program with the mini Bambu library under
    resources\\profiles\\BBL plus a second, NOT installed vendor
    (Custom), and Orca's config folder under sandbox\\AppData with
    BBL as the one installed vendor and one user preset. Point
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


_FAKE_ANYCUBIC_LIBRARY = {
    "machine": {
        "fdm_anycubic_common": {
            "instantiation": "false",
            "printable_area": ["0x0", "250x0", "250x250", "0x250"],
            "printable_height": "250",
        },
        "Anycubic Kobra S1 0.4 nozzle": {
            "instantiation": "true", "inherits": "fdm_anycubic_common",
            "nozzle_diameter": ["0.4"],
            "default_print_profile":
                "0.20mm Standard @Anycubic Kobra S1 0.4 nozzle",
            "default_filament_profile":
                ["Generic PLA @Anycubic Kobra S1 0.4 nozzle"],
        },
        "Anycubic Kobra 3 0.4 nozzle": {
            "instantiation": "true", "inherits": "fdm_anycubic_common",
            "nozzle_diameter": ["0.4"],
        },
    },
    "process": {
        "fdm_process_anycubic_common": {
            "instantiation": "false", "wall_loops": "2",
            "sparse_infill_density": "15%", "layer_height": "0.2",
        },
        "0.20mm Standard @Anycubic Kobra S1 0.4 nozzle": {
            "instantiation": "true",
            "inherits": "fdm_process_anycubic_common", "wall_loops": "3",
        },
        "0.20mm Standard @Anycubic Kobra 3 0.4 nozzle": {
            "instantiation": "true",
            "inherits": "fdm_process_anycubic_common",
        },
    },
    "filament": {
        "fdm_filament_anycubic_pla": {
            "instantiation": "false", "nozzle_temperature": ["210"],
            "filament_type": ["PLA"],
        },
        "Generic PLA @Anycubic Kobra S1 0.4 nozzle": {
            "instantiation": "true", "inherits": "fdm_filament_anycubic_pla",
        },
        "Anycubic PLA @Anycubic Kobra 3 0.4 nozzle": {
            "instantiation": "true", "inherits": "fdm_filament_anycubic_pla",
            "nozzle_temperature": ["215"],
        },
    },
}


def make_fake_anycubic(sandbox):
    """A stub AnycubicSlicerNext.exe with a mini Anycubic library and
    NO config folder (the program has never been launched)."""
    root = Path(sandbox) / "FakeAnycubic"
    exe = root / "AnycubicSlicerNext.exe"
    root.mkdir(parents=True, exist_ok=True)
    exe.write_bytes(b"")
    for scope, presets in _FAKE_ANYCUBIC_LIBRARY.items():
        folder = root / "resources" / "profiles" / "Anycubic" / scope
        folder.mkdir(parents=True, exist_ok=True)
        for name, data in presets.items():
            (folder / f"{name}.json").write_text(
                json.dumps(data, indent=2), encoding="utf-8")
    return exe


def real_orca_exe():
    """OrcaSlicer where the app itself finds it, or None."""
    import backends
    path = backends.get_backend("orca").detect_exe()
    return Path(path) if path else None


def real_anycubic_exe():
    path = Path(r"C:\Program Files\AnycubicSlicerNext\AnycubicSlicerNext.exe")
    return path if path.is_file() else None
