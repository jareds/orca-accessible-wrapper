"""orca_opc.py - read OrcaSlicer 2.5's packed preset files (.opc).

From OrcaSlicer 2.5 a release ships no profile JSON: each vendor's
system presets come as one binary file, <vendor>.opc, in the install's
resources\\profiles\\ and (after the first start or a profile update)
in %APPDATA%\\OrcaSlicer\\system\\. This module reads one into the same
shape the JSON files had, so profiles.py's merge logic, preset lists
and key scopes work unchanged.

Written for Orca-Accessible-Wrapper from the format as OrcaSlicer's
src/libslic3r/PresetCacheFormat.cpp defines it (cache version 2), and
checked byte for byte against the BBL, Custom and OrcaFilamentLibrary
files OrcaSlicer 2.5.4 installs (2026-12-22). Everything is
little-endian; strings and vectors carry a uint64 length (cereal's
size_type), the preset lists and config blocks a uint32 count.

  header (20 bytes)  magic "ZCRO", uint32 version (2), uint64 body
                     size, uint32 CRC-32 of the body
  body               uint32 cache version (2), string vendor name,
                     string vendor version
                     option dictionary: vector<string> keys,
                     vector<uint16> types, vector<string> enum names
                     vendor map (VendorProfile: printer models etc.)
                     process, filament, machine preset lists
                     uint64 parse_errors

Each preset holds only its own values (its diff); "inherits" and the
new "includes" name the presets it is layered over, as in the JSON.
Values come back as the JSON text forms: "0.2", "15%", "0x0" in a
list of points but "0.5,0.5" for a single point, "1",
an enum's name, "nil" for a nullable list's empty slot; list types as
lists of those strings.

A file with another magic, version or checksum is refused with
OpcError rather than misread: the format belongs to OrcaSlicer and may
change in a later release.
"""

import functools
import math
import struct
import zlib
from pathlib import Path

MAGIC = b"ZCRO"
SUPPORTED_VERSION = 2
HEADER_SIZE = 20
SCOPES = ("process", "filament", "machine")   # the file's list order

# OrcaSlicer's ConfigOptionType (libslic3r/Config.hpp).
VECTOR = 0x4000
CO_FLOAT, CO_INT, CO_STRING, CO_PERCENT, CO_FLOAT_OR_PERCENT = 1, 2, 3, 4, 5
CO_POINT, CO_POINT3, CO_BOOL, CO_ENUM = 6, 7, 8, 9
CO_POINTS_GROUPS, CO_INTS_GROUPS = VECTOR | 10, VECTOR | 11

_INT_NIL = 0x7FFFFFFF
_BOOL_NIL = 0xFF


class OpcError(Exception):
    """The file is not a preset file this reader understands."""


def number_text(value):
    """A double as the profile JSON writes it: '0.2', '6000', '-1.5'."""
    if math.isnan(value):
        return "nil"
    if value == int(value) and abs(value) < 1e15:
        return str(int(value))
    return repr(value)


class _Reader:
    def __init__(self, data, offset=0):
        self.data = data
        self.pos = offset

    def take(self, n):
        end = self.pos + n
        if end > len(self.data):
            raise OpcError("The preset file ends early.")
        chunk = self.data[self.pos:end]
        self.pos = end
        return chunk

    def unpack(self, fmt):
        size = struct.calcsize(fmt)
        return struct.unpack(fmt, self.take(size))

    def u8(self):
        return self.take(1)[0]

    def u16(self):
        return self.unpack("<H")[0]

    def u32(self):
        return self.unpack("<I")[0]

    def i32(self):
        return self.unpack("<i")[0]

    def u64(self):
        return self.unpack("<Q")[0]

    def f64(self):
        return self.unpack("<d")[0]

    def size(self):
        n = self.u64()
        if n > len(self.data) - self.pos:
            raise OpcError("The preset file has an impossible length.")
        return n

    def string(self):
        return self.take(self.size()).decode("utf-8", errors="replace")

    def strings(self):
        return [self.string() for _ in range(self.size())]


def _point(r):
    return f"{number_text(r.f64())}x{number_text(r.f64())}"


def _int_text(v):
    return "nil" if v == _INT_NIL else str(v)


def _value(r, kind, enum_names):
    """One option's value, decoded by its dictionary type."""
    base = kind & ~VECTOR
    if kind in (CO_ENUM, VECTOR | CO_ENUM):
        values = []
        for _ in range(r.u32()):
            index = r.u16()
            if index == 0:
                # Unnamed: the raw int follows; INT_MAX is a nullable
                # list's empty slot (filament_z_hop_types), "nil".
                values.append(_int_text(r.i32()))
            elif index < len(enum_names):
                values.append(enum_names[index])
            else:
                raise OpcError("An enum value names no known choice.")
        if kind == CO_ENUM:
            return values[0] if values else ""
        return values
    if kind == CO_POINTS_GROUPS:
        return [[_point(r) for _ in range(r.size())]
                for _ in range(r.size())]
    if kind == CO_INTS_GROUPS:
        return [[_int_text(r.i32()) for _ in range(r.size())]
                for _ in range(r.size())]
    if kind == VECTOR | CO_POINT:
        # ConfigOptionPoints writes a raw size_t, then the doubles.
        return [_point(r) for _ in range(r.u64())]
    if kind & VECTOR:
        return [_scalar(r, base) for _ in range(r.size())]
    return _scalar(r, base)


def _scalar(r, base):
    if base == CO_FLOAT:
        return number_text(r.f64())
    if base == CO_PERCENT:
        v = r.f64()
        return "nil" if math.isnan(v) else number_text(v) + "%"
    if base == CO_FLOAT_OR_PERCENT:
        v = r.f64()
        percent = r.u8()
        if math.isnan(v):
            return "nil"
        return number_text(v) + ("%" if percent else "")
    if base == CO_INT:
        return _int_text(r.i32())
    if base == CO_STRING:
        return r.string()
    if base == CO_BOOL:
        b = r.u8()
        return "nil" if b == _BOOL_NIL else ("1" if b else "0")
    # A single point is written "0.5,0.5" (a list of points uses "x").
    if base == CO_POINT:
        return f"{number_text(r.f64())},{number_text(r.f64())}"
    if base == CO_POINT3:
        x, y, z = r.f64(), r.f64(), r.f64()
        return f"{number_text(x)},{number_text(y)},{number_text(z)}"
    raise OpcError(f"Unknown option type {base} in the preset file.")


def _skip_vendors(r):
    """The vendor map (VendorProfile, its PrinterModels): read past it,
    keeping only the printer model names."""
    models = []
    for _ in range(r.size()):
        r.string()                        # map key
        r.string(); r.string()            # name, id
        r.string()                        # config_version (Semver text)
        r.string(); r.string()            # update url, changelog url
        for _ in range(r.size()):         # PrinterModel
            r.string()                    # id
            models.append(r.string())     # name
            r.string()                    # model_id
            r.u8()                        # technology
            r.string()                    # family
            for _ in range(r.size()):     # variants
                r.string()
            r.strings()                   # default_materials
            r.strings()                   # not_support_bed_types
            for _ in range(9):            # bed model .. hotend model
                r.string()
        r.strings()                       # default_filaments
        r.strings()                       # default_sla_materials
    return models


def parse(data, expected_vendor=None):
    """Decode a whole .opc file's bytes. Returns a dict:
    {"vendor", "version", "models", "presets": {scope: {name: preset}}}
    where each preset is the JSON-shaped dict a profile file held:
    "name", "type", "inherits", "includes", "instantiation",
    "description", "setting_id", "filament_id", "renamed_from",
    "sub_path", plus every option the preset sets."""
    if len(data) < HEADER_SIZE or data[:4] != MAGIC:
        raise OpcError("This is not an OrcaSlicer preset file.")
    version, body_size, crc = struct.unpack_from("<IQI", data, 4)
    if version != SUPPORTED_VERSION:
        raise OpcError(
            f"This OrcaSlicer preset file is format version {version}; "
            f"Orca-Accessible-Wrapper reads version {SUPPORTED_VERSION}. A newer "
            "OrcaSlicer changed how it stores its presets.")
    body = data[HEADER_SIZE:]
    if body_size != len(body):
        raise OpcError("The preset file's length does not match its "
                       "header - it may be damaged or partly written.")
    if zlib.crc32(body) & 0xFFFFFFFF != crc:
        raise OpcError("The preset file failed its checksum - it may be "
                       "damaged.")
    r = _Reader(body)
    if r.u32() != SUPPORTED_VERSION:
        raise OpcError("The preset file's format version is not one "
                       "Orca-Accessible-Wrapper reads.")
    vendor = r.string()
    vendor_version = r.string()
    if expected_vendor and vendor != expected_vendor:
        raise OpcError(f"The preset file is for {vendor}, not "
                       f"{expected_vendor}.")
    keys = r.strings()
    types = [r.u16() for _ in range(r.size())]
    enum_names = r.strings()
    if len(keys) != len(types):
        raise OpcError("The preset file's option table is inconsistent.")
    models = _skip_vendors(r)

    presets = {}
    for scope in SCOPES:
        table = {}
        for _ in range(r.u32()):
            name = r.string()
            sub_path = r.string()
            options = {}
            for _ in range(r.u32()):
                index = r.u16()
                if index >= len(keys):
                    raise OpcError("A preset names an unknown option.")
                options[keys[index]] = _value(r, types[index], enum_names)
            preset = {"name": name, "type": scope, "sub_path": sub_path}
            preset.update(options)
            preset["inherits"] = r.string()
            preset["includes"] = r.strings()
            preset["description"] = r.string()
            preset["instantiation"] = r.string()
            preset["setting_id"] = r.string()
            preset["filament_id"] = r.string()
            preset["renamed_from"] = r.strings()
            table[name] = preset
        presets[scope] = table
    r.u64()                               # parse_errors
    if r.pos != len(body):
        raise OpcError("The preset file has data Orca-Accessible-Wrapper does not "
                       "understand after its presets.")
    return {"vendor": vendor, "version": vendor_version,
            "models": models, "presets": presets}


@functools.lru_cache(maxsize=16)
def _load_cached(path_str, mtime_ns, size):
    return parse(Path(path_str).read_bytes(), Path(path_str).stem)


def load(path):
    """parse() a file on disk, cached until the file changes."""
    p = Path(path)
    try:
        st = p.stat()
    except OSError as e:
        raise OpcError(f"The preset file {p.name} could not be read: {e}")
    try:
        return _load_cached(str(p), st.st_mtime_ns, st.st_size)
    except OSError as e:
        raise OpcError(f"The preset file {p.name} could not be read: {e}")


# ------------------------------------------------------------ library

# Bookkeeping the .opc adds on top of the JSON's (profiles.META_KEYS).
_OPC_META = {"includes", "renamed_from", "sub_path"}


class OpcLibrary:
    """A slicer's system presets across its installed .opc files.

    paths: the files in lookup order (the slicer's own vendors first).
    A preset's "inherits" and "includes" may name a preset in another
    file of the same slicer (Orca's Custom filaments build on
    OrcaFilamentLibrary's "Generic ... @System"), so every lookup
    searches all of them.
    """

    def __init__(self, paths):
        self.paths = [Path(p) for p in paths]

    def _libs(self):
        """Each file decoded, one at a time and only as far as needed
        (load() caches them until they change)."""
        for path in self.paths:
            yield load(path)

    def find(self, scope, name):
        for lib in self._libs():
            preset = lib["presets"][scope].get(name)
            if preset is not None:
                return preset
        return None

    def names(self, scope):
        """Instantiable preset names of one scope, sorted."""
        names = set()
        for lib in self._libs():
            for name, preset in lib["presets"][scope].items():
                if preset.get("instantiation", "").lower() == "true":
                    names.add(name)
        return sorted(names)

    def layers(self, scope, name, meta_keys, _depth=0):
        """A system preset merged with everything it builds on: its
        "inherits" parent first, then each "includes" entry in order,
        then its own values (OrcaSlicer's layering). Bookkeeping keys
        are dropped. Raises KeyError naming a missing preset."""
        if _depth > 10:
            raise RecursionError(f"Inheritance chain too deep for {name}.")
        preset = self.find(scope, name)
        if preset is None:
            raise KeyError(name)
        merged = {}
        if preset.get("inherits"):
            merged.update(self.layers(scope, preset["inherits"],
                                      meta_keys, _depth + 1))
        for include in preset.get("includes") or []:
            merged.update(self.layers(scope, include, meta_keys,
                                      _depth + 1))
        for key, value in preset.items():
            if key not in meta_keys and key not in _OPC_META:
                merged[key] = value
        return merged

    def scopes(self, meta_keys):
        """{key: scope} from every preset - machine and filament last,
        so they win ties (see profiles._scopes_from_library)."""
        found = {}
        for scope in ("process", "machine", "filament"):
            for lib in self._libs():
                for preset in lib["presets"][scope].values():
                    for key in preset:
                        if key not in meta_keys and key not in _OPC_META:
                            found[key] = scope
        return found
