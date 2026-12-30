"""orca_presets.py - OrcaSlicer's preset library: every printer, print
profile and filament it ships, plus the user's own saved presets.

Where they are. Each manufacturer ("vendor") is one library:

- OrcaSlicer 2.5 ships one packed file each, <Vendor>.opc (orca_opc.py),
  in <install>/resources/profiles/. Its first start copies the chosen
  ones to its config folder, system/, and updates them there; that copy
  is read first. The folders beside them hold only pictures.
- OrcaSlicer 2.4 ships JSON folders, <Vendor>/{machine,process,filament}/.
- Presets the user saved are JSON in the config folder,
  user/<account>/{machine,process,filament}/.

EVERY shipped manufacturer is read, not only the ones ticked in
OrcaSlicer's own first-start window: someone who cannot use that window
must still find their printer.

How a preset is put together. It holds only its own values; "inherits"
names its parent and "includes" (2.5) templates layered on top. Names of
finished presets are unique across all files, but the building blocks
are not: 137 filament bases ("fdm_filament_pla"...) exist in several
files with different values (checked on 2.5.4). So a parent is looked up
in the file the child came from first, and then in OrcaFilamentLibrary,
the manufacturer-neutral filaments others build on - as OrcaSlicer does.

Which presets fit a printer is OrcaSlicer's own rule: the preset's
compatible_printers list, else its compatible_printers_condition, else
it fits every printer of its library.

This module also answers which SCOPE a setting key belongs to - process,
filament or machine. The project file's different_settings_to_system
list has one slot per scope, and a changed key must be registered in the
right slot or the slicer silently discards the change.
"""

import functools
import json
import re
from pathlib import Path

import orca_opc
import orca_program
import settings_catalog

SCOPES = ("process", "filament", "machine")
# The manufacturer-neutral filaments ("Generic PLA @System").
SHARED = "OrcaFilamentLibrary"

# Keys in a preset that are bookkeeping, not slicer settings.
META_KEYS = {
    "type", "name", "inherits", "from", "setting_id", "instantiation",
    "description", "filament_id", "filament_settings_id", "print_settings_id",
    "printer_settings_id", "printer_model", "printer_variant",
    "compatible_printers", "compatible_printers_condition",
    "compatible_prints", "compatible_prints_condition",
    "upward_compatible_machine", "default_print_profile",
    "default_filament_profile", "includes", "renamed_from", "sub_path",
}
# Bookkeeping a project must follow when its preset changes: the engine
# refuses to slice when the project's print_compatible_printers does not
# name its printer, and printer_model says which printer a file is for.
CARRIED_META = ("compatible_printers", "compatible_printers_condition",
                "printer_model", "printer_variant")

# Manufacturers whose library name is not how people know them.
MAKER_NAMES = {
    "BBL": "Bambu Lab",
    "Custom": "Generic printers (Klipper, Marlin and others)",
    "FELIX Printers": "FELIX",
    "FLSun": "FLSUN",
    "Lulzbot": "LulzBot",
    "Qidi": "QIDI",
    "Ratrig": "RatRig",
}


class ProfileError(Exception):
    """Raised for anything the UI should show as a friendly error."""


# ------------------------------------------------------- the libraries


def shipped_profiles(slicer_exe):
    """The install's profiles folder (it may not exist), or None.

    <program folder>/resources/profiles on Windows and in an unpacked
    AppImage; a Linux package keeps the program in bin/ and the rest in
    share/OrcaSlicer/, and an AppImage's own program sits in bin/ too.
    """
    if not slicer_exe:
        return None
    folder = Path(slicer_exe).parent
    first = folder / "resources" / "profiles"
    for root in (first, folder.parent / "resources" / "profiles",
                 folder.parent / "share" / "OrcaSlicer" / "profiles"):
        if root.is_dir():
            return root
    return first


def _sources(slicer_exe):
    """((vendor, path, stamp), ...) for every library there is, sorted.
    The stamp changes when the file does, so caches keyed on it stay
    honest while OrcaSlicer updates its presets."""
    shipped = shipped_profiles(slicer_exe)
    if shipped is None or not shipped.is_dir():
        return ()
    found = {p.stem: p for p in shipped.glob("*.opc")}
    if found:
        root = orca_program.config_folder()
        if root is not None:
            found.update({p.stem: p for p in (root / "system").glob("*.opc")})
    else:
        found = {p.name: p for p in shipped.iterdir()
                 if any((p / scope).is_dir() for scope in SCOPES)}
    out = []
    for vendor in sorted(found, key=str.lower):
        try:
            st = found[vendor].stat()
        except OSError:
            continue
        out.append((vendor, str(found[vendor]), (st.st_mtime_ns, st.st_size)))
    return tuple(out)


@functools.lru_cache(maxsize=12)
def _library(source):
    """One vendor's presets, {scope: {name: preset}}. Raises OpcError."""
    vendor, path, _stamp = source
    path = Path(path)
    if path.suffix.lower() == ".opc":
        try:
            return orca_opc.parse(path.read_bytes(), vendor)["presets"]
        except OSError as e:
            raise orca_opc.OpcError(
                f"The preset file {path.name} could not be read: {e}")
    presets = {scope: {} for scope in SCOPES}
    for scope in SCOPES:
        for file in sorted((path / scope).rglob("*.json")):
            try:
                data = json.loads(file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict):
                presets[scope][str(data.get("name") or file.stem)] = data
    return presets


class _Index:
    """What is where, across all libraries. Built once (about a second
    for the 72 files of OrcaSlicer 2.5.4), then kept: the libraries
    themselves are large and only a few are held at a time."""

    def __init__(self, sources):
        self.source = {s[0]: s for s in sources}
        self.vendor = {scope: {} for scope in SCOPES}
        self.scopes = {}
        self.problems = []
        # Bambu Lab's library knows the most keys: it is asked first.
        for source in sorted(sources, key=lambda s: s[0] != "BBL"):
            try:
                library = _library(source)
            except orca_opc.OpcError as e:
                self.problems.append(f"{source[0]}: {e}")
                continue
            own = {}
            # machine and filament last, so they win ties.
            for scope in ("process", "machine", "filament"):
                for name, preset in library[scope].items():
                    if str(preset.get("instantiation", "")
                           ).lower() == "true":
                        self.vendor[scope].setdefault(name, source[0])
                    for key in preset:
                        if key not in META_KEYS:
                            own[key] = scope
            for key, scope in own.items():
                self.scopes.setdefault(key, scope)

    def names(self, scope, vendor=None):
        return sorted(n for n, v in self.vendor[scope].items()
                      if vendor in (None, v))


@functools.lru_cache(maxsize=4)
def _index_of(sources):
    return _Index(sources)


def _index(slicer_exe):
    return _index_of(_sources(slicer_exe))


def library_problem(slicer_exe):
    """Why no printer can be listed, in words, or "" when some can."""
    index = _index(slicer_exe)
    if index.vendor["machine"]:
        return ""
    if index.problems:
        return ("OrcaSlicer's preset library could not be read: "
                + index.problems[0])
    return ("OrcaSlicer's preset library was not found next to its "
            "program - check the program path in Settings.")


# -------------------------------------------------------- user presets


def _user_presets(scope):
    """{name: preset} the user saved, freshly read - a cache would hide
    one saved minutes ago."""
    found = {}
    root = orca_program.config_folder()
    if root is None or not (root / "user").is_dir():
        return found
    for file in sorted((root / "user").glob(f"*/{scope}/*.json")):
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            found[str(data.get("name") or file.stem)] = data
    return found


def list_user_presets(scope):
    """The names of the user's own saved presets of one scope, sorted."""
    return sorted(_user_presets(scope))


# ------------------------------------------------------ finding presets


def list_presets(slicer_exe, scope):
    """Every finished system preset of one scope, sorted by name."""
    return _index(slicer_exe).names(scope)


def _find(index, scope, name, vendors):
    """(preset, vendor) from the first of the vendors that has it."""
    for vendor in vendors:
        source = index.source.get(vendor)
        if source is None:
            continue
        try:
            preset = _library(source)[scope].get(name)
        except orca_opc.OpcError:
            continue
        if preset is not None:
            return preset, vendor
    return None, None


def _start(index, scope, name):
    """(preset, vendor) for a system preset asked for by name."""
    vendor = index.vendor[scope].get(name)
    return _find(index, scope, name,
                 [vendor] if vendor else list(index.source))


def _chain(slicer_exe, scope, name):
    """A preset, its parent, its parent's parent...: (name, preset)."""
    index, users = _index(slicer_exe), _user_presets(scope)
    vendor, seen = None, set()
    while name and name not in seen:
        seen.add(name)
        if vendor is None and name in users:
            preset = users[name]
        elif vendor is None:
            preset, vendor = _start(index, scope, name)
        else:
            preset, vendor = _find(index, scope, name, (vendor, SHARED))
        if preset is None:
            return
        yield name, preset
        name = preset.get("inherits")


def _layers(index, scope, preset, vendor, depth=0):
    """A system preset over everything it builds on: its parent, then
    each include in order, then its own values."""
    if depth > 12:
        raise ProfileError("A preset's inheritance chain is too deep.")
    merged = {}
    for parent in [preset.get("inherits")] + list(
            preset.get("includes") or []):
        if not parent:
            continue
        data, where = _find(index, scope, parent, (vendor, SHARED))
        if data is None:
            raise ProfileError(f"The {scope} preset {parent}, which "
                               "another one builds on, is missing from "
                               "OrcaSlicer's library.")
        merged.update(_layers(index, scope, data, where, depth + 1))
    merged.update((k, v) for k, v in preset.items() if k not in META_KEYS)
    return merged


def resolve_preset(slicer_exe, scope, name):
    """All settings of a preset, everything it builds on included.
    Bookkeeping keys are dropped. Raises ProfileError."""
    index, users = _index(slicer_exe), _user_presets(scope)
    own, seen = [], set()
    while name in users and name not in seen:
        seen.add(name)
        own.append(users[name])
        name = users[name].get("inherits")
    merged = {}
    if name or not own:
        preset, vendor = _start(index, scope, name)
        if preset is None:
            if not index.vendor[scope]:
                raise ProfileError(library_problem(slicer_exe)
                                   or "OrcaSlicer's library is empty.")
            raise ProfileError(f"No {scope} preset named {name} in "
                               "OrcaSlicer's library or among your own "
                               "saved presets.")
        merged = _layers(index, scope, preset, vendor)
    for data in reversed(own):
        merged.update((k, v) for k, v in data.items() if k not in META_KEYS)
    return merged


def preset_meta(slicer_exe, scope, name, keys=CARRIED_META):
    """The bookkeeping keys a preset ends up with - the nearest one along
    its chain wins; {} when there is no such preset."""
    meta = {}
    for _name, preset in _chain(slicer_exe, scope, name):
        for key in keys:
            if key not in meta and preset.get(key) not in (None, "", []):
                meta[key] = preset[key]
    return meta


# -------------------------------------------------------------- printers


def makers(slicer_exe):
    """[(library name, shown name, number of printers)], by shown name."""
    counts = {}
    for vendor in _index(slicer_exe).vendor["machine"].values():
        counts[vendor] = counts.get(vendor, 0) + 1
    return sorted(((v, MAKER_NAMES.get(v, v), n) for v, n in counts.items()),
                  key=lambda row: row[1].lower())


def printers(slicer_exe, maker):
    """One manufacturer's printers, each with its nozzle size."""
    return _index(slicer_exe).names("machine", maker)


def is_printer(slicer_exe, name):
    return (name in _index(slicer_exe).vendor["machine"]
            or name in _user_presets("machine"))


_TERM = re.compile(r"(\w+)(?:\[0\])?\s*(?:(=~|!~|==|!=)\s*(.+))?")


def _meets(condition, settings):
    """A compatible_printers_condition against a printer's settings.
    Covers what OrcaSlicer 2.5.4's library uses: terms joined by "and",
    each a match (=~ !~ /regex/), a comparison (== !=) or a bare
    yes-or-no key. Anything else counts as met, so a preset is offered
    needlessly rather than hidden."""
    for term in condition.split(" and "):
        m = _TERM.fullmatch(term.strip())
        if not m:
            continue
        key, op, want = m.groups()
        have = settings.get(key, "")
        if isinstance(have, list):
            have = have[0] if have else ""
        have = str(have)
        if op is None:
            met = have not in ("", "0")
        elif op in ("=~", "!~"):
            met = (re.fullmatch(want.strip().strip("/"), have, re.S)
                   is not None) == (op == "=~")
        else:
            want = want.strip().strip('"')
            try:
                same = float(have) == float(want)
            except ValueError:
                same = have == want
            met = same == (op == "==")
        if not met:
            return False
    return True


def fitting_presets(slicer_exe, scope, printer):
    """The system presets of one scope OrcaSlicer would offer for this
    printer: its manufacturer's own first, then - for filaments - the
    manufacturer-neutral ones."""
    sources = _sources(slicer_exe)
    index = _index_of(sources)
    # A printer the user saved fits what the printer it is based on fits.
    names = {n for n, _p in _chain(slicer_exe, "machine", printer)}
    vendor = next((index.vendor["machine"][n] for n in names
                   if n in index.vendor["machine"]), None)
    if vendor is None:
        return []
    settings = None
    fits = []
    for library in ([vendor, SHARED] if scope == "filament" else [vendor]):
        for name, meta in _compatibility(sources, scope, library):
            if "compatible_printers" in meta:
                if not names.intersection(meta["compatible_printers"]):
                    continue
            elif "compatible_printers_condition" in meta:
                if settings is None:
                    settings = resolve_preset(slicer_exe, "machine", printer)
                if not _meets(meta["compatible_printers_condition"],
                              settings):
                    continue
            fits.append(name)
    return fits


@functools.lru_cache(maxsize=8)
def _compatibility(sources, scope, vendor):
    """[(preset, {its compatibility keys})] for one library's finished
    presets, each key from the nearest preset along the chain."""
    index = _index_of(sources)
    table = []
    for name in index.names(scope, vendor):
        meta = {}
        preset, where = _find(index, scope, name, (vendor,))
        for _ in range(12):
            if preset is None:
                break
            for key in ("compatible_printers",
                        "compatible_printers_condition"):
                if key not in meta and preset.get(key):
                    meta[key] = preset[key]
            parent = preset.get("inherits")
            if not parent:
                break
            preset, where = _find(index, scope, parent, (where, SHARED))
        table.append((name, meta))
    return table


def preset_choices(slicer_exe, printer):
    """What the Printer and presets tab offers: {"process", "filament",
    "machine"} - the first two for this printer (everything when the
    library does not know the printer), always with the user's own."""
    out = {}
    for scope in ("process", "filament"):
        names = (fitting_presets(slicer_exe, scope, printer)
                 or list_presets(slicer_exe, scope))
        out[scope] = names + [n for n in list_user_presets(scope)
                              if n not in names]
    machines = list_presets(slicer_exe, "machine")
    out["machine"] = machines + [n for n in list_user_presets("machine")
                                 if n not in machines]
    return out


def _best(names, wanted):
    """The first name holding the earliest wanted text, else the first."""
    for text in wanted:
        for name in names:
            if text in name:
                return name
    return names[0] if names else ""


def default_presets(slicer_exe, printer):
    """(print profile, filament) a new project for this printer starts
    with: the printer's own defaults when they exist and fit it. About
    a fifth of the library's printers name one that does not (checked on
    2.5.4) - then the nearest thing that does."""
    meta = preset_meta(slicer_exe, "machine", printer,
                       keys=("default_print_profile",
                             "default_filament_profile"))
    process = str(meta.get("default_print_profile") or "").strip()
    fits = fitting_presets(slicer_exe, "process", printer)
    if process not in fits:
        process = _best(fits, ("0.20mm Standard", "0.2mm Standard",
                               "Standard", "0.20mm", "0.2mm"))
    filament = meta.get("default_filament_profile") or ""
    if isinstance(filament, list):
        filament = filament[0] if filament else ""
    filament = str(filament).split(";")[0].strip().strip('"')
    fits = fitting_presets(slicer_exe, "filament", printer)
    if filament not in fits:
        kind = filament.split("@")[0].strip()
        filament = _best(fits, ([kind] if kind else [])
                         + ["Generic PLA @", "Generic PLA", "PLA Basic",
                            "PLA"])
    return process, filament


# ------------------------------------------------------------ key scopes


# For keys no library names (or no library at all): by prefix, close
# enough to OrcaSlicer's naming for the bookkeeping.
_FALLBACK_FILAMENT_PREFIXES = (
    "filament_", "nozzle_temperature", "fan_", "temperature_vitrification",
    "slow_down_", "close_fan_", "full_fan_speed_layer", "additional_cooling",
    "overhang_fan_", "cool_plate_temp", "eng_plate_temp", "hot_plate_temp",
    "textured_plate_temp", "supertack_plate_temp", "reduce_fan_stop_start_freq",
    "pressure_advance", "enable_pressure_advance", "chamber_temperature",
    "activate_air_filtration", "during_print_exhaust_fan_speed",
    "complete_print_exhaust_fan_speed", "required_nozzle_HRC",
    "impact_strength_z", "counter_", "circle_compensation_speed",
)
_FALLBACK_MACHINE_PREFIXES = (
    "machine_", "printable_", "printer_", "nozzle_diameter", "extruder_",
    "retraction_", "retract_", "z_hop", "wipe", "deretraction_",
    "nozzle_volume", "nozzle_type", "bed_", "best_object_pos", "grab_length",
    "cooling_chamber", "change_filament_gcode", "time_lapse_gcode",
    "head_wrap_detect_zone", "auxiliary_fan", "support_air_filtration",
    "support_chamber_temp_control", "scan_first_layer", "upward_compatible_",
    "default_nozzle_volume_type", "gcode_flavor", "silent_mode",
    "scale_pa_with_flow", "single_extruder_multi_material", "template_custom_gcode",
    "thumbnail_size", "use_relative_e_distances", "extruder_clearance_",
    "fan_speedup_time", "fan_kickstart", "hotend_cooling_rate", "hotend_heating_rate",
)


@functools.lru_cache(maxsize=8)
def _learned_scopes(slicer_exe):
    # Asked for every setting on a page, so without checking the files
    # again: which scope a key belongs to does not change.
    return _index(slicer_exe).scopes


def scope_of(slicer_exe, key):
    """'process' | 'filament' | 'machine' for a settings key."""
    if slicer_exe:
        scopes = _learned_scopes(str(slicer_exe))
        if key in scopes:
            return scopes[key]
    if settings_catalog.is_print_setting(key):
        return "process"
    for prefix in _FALLBACK_FILAMENT_PREFIXES:
        if key.startswith(prefix):
            return "filament"
    for prefix in _FALLBACK_MACHINE_PREFIXES:
        if key.startswith(prefix):
            return "machine"
    return "process"
