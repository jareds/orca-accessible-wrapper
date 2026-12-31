"""send_print.py - what is about to be sent to Bambuddy, and into which slots.

Everything here is worked out from the sliced file itself and from what
Bambuddy says about its printers. bambuddy.py does the talking.
"""

import json
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

from errors import ProjectError

EXTERNAL = 254  # the holder for a spool outside the AMS

# How Bambuddy numbers the slots over all units, by its "ams_type"
# (Bambu Studio's numbers; see utils/tray_ids.py in its source code).
_AMS_HT = 4
_FIRST_SLOT = {5: 24, 6: 28, 7: 37}

# A model by its short name: Bambuddy's word for it, OrcaSlicer's, or the
# code the printers themselves use. Compared without spaces and hyphens.
_MODELS = {
    "X1CARBON": "X1C", "BLP001": "X1C", "BLP002": "X1", "C13": "X1E",
    "C11": "P1P", "C12": "P1S", "N7": "P2S", "N6": "X2D", "N9": "A2L",
    "A11": "A1", "N2S": "A1", "A12": "A1MINI", "N1": "A1MINI",
    "A04": "A1MINI", "A1M": "A1MINI", "O1D": "H2D", "O1E": "H2DPRO",
    "O2D": "H2DPRO", "O1C": "H2C", "O1C2": "H2C", "O1S": "H2S",
    "N10": "H3C",
}

_COLOURS = {
    "black": (15, 15, 15), "dark grey": (75, 75, 75),
    "grey": (135, 135, 135), "light grey": (195, 195, 195),
    "white": (250, 250, 250), "red": (215, 25, 30),
    "dark red": (125, 15, 20), "orange": (245, 125, 40),
    "yellow": (250, 220, 40), "beige": (225, 205, 165),
    "brown": (115, 70, 35), "green": (30, 165, 65),
    "light green": (140, 220, 110), "dark green": (20, 85, 45),
    "turquoise": (50, 190, 185), "light blue": (130, 195, 240),
    "blue": (25, 95, 210), "dark blue": (20, 35, 105),
    "purple": (125, 50, 165), "pink": (240, 130, 180),
}


def model_id(name):
    """A printer model reduced to what can be compared; "" if unknown."""
    short = re.sub(r"^bambu ?lab ", "", (name or "").strip(), flags=re.I)
    short = re.sub(r"[ \-]", "", short).upper()
    return _MODELS.get(short, short)


def _rgb(colour):
    """(r, g, b) of "#RRGGBB" or "RRGGBBAA", or None when there is none."""
    m = re.fullmatch(r"#?([0-9a-f]{6})([0-9a-f]{2})?", colour or "", re.I)
    if not m or m[2] == "00":
        return None
    return tuple(int(m[1][i:i + 2], 16) for i in (0, 2, 4))


def _distance(a, b):
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


def colour_word(colour):
    """The nearest colour that has a plain name, or ""."""
    rgb = _rgb(colour)
    if rgb is None:
        return ""
    return min(_COLOURS, key=lambda name: _distance(_COLOURS[name], rgb))


def spool_words(material, colour):
    return ", ".join(filter(None, (material, colour_word(colour))))


# ------------------------------------------------------- the sliced file


def read_plate(path, plate):
    """What the sliced file says about one of its plates."""
    try:
        with zipfile.ZipFile(path) as z:
            info = ET.fromstring(z.read("Metadata/slice_info.config"))
            try:
                used = json.loads(z.read("Metadata/project_settings.config"))
            except KeyError:
                used = {}
    except (OSError, KeyError, ValueError, ET.ParseError,
            zipfile.BadZipFile):
        raise ProjectError("The sliced file could not be read. Slice the "
                           "project again.") from None
    for found in info.iter("plate"):
        meta = {m.get("key"): m.get("value") or ""
                for m in found.findall("metadata")}
        if (meta.get("index") or "1") == str(plate):
            break
    else:
        raise ProjectError("The sliced file has no such plate.")

    names = used.get("filament_settings_id") or []
    filaments = []
    for f in found.findall("filament"):
        try:
            slot, grams = int(f.get("id")), float(f.get("used_g") or 0)
        except (TypeError, ValueError):
            continue
        if slot < 1 or grams <= 0:
            continue
        filaments.append({
            "slot": slot, "grams": grams,
            "name": names[slot - 1] if slot <= len(names) else "",
            "material": f.get("type") or "", "colour": f.get("color") or ""})
    if not filaments:
        raise ProjectError("The sliced file does not say which filament it "
                           "uses. Slice the project again.")
    try:
        time_s = float(meta.get("prediction") or 0)
    except ValueError:
        time_s = 0.0
    return {
        "plate": int(plate),
        "model": used.get("printer_model") or meta.get("printer_model_id")
        or "",
        "nozzle": (meta.get("nozzle_diameters") or "").split(",")[0],
        "bed": used.get("curr_bed_type") or "",
        "time_s": time_s,
        "grams": sum(f["grams"] for f in filaments),
        "filaments": sorted(filaments, key=lambda f: f["slot"]),
    }


def upload_name(stem):
    """A file name that Bambuddy and the printer's memory card accept."""
    ending = ".gcode.3mf"
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "_", stem).strip(" .")
    while len((stem + ending).encode("utf-8")) > 200:
        stem = stem[:-1]
    return (stem.rstrip(" .") or "print") + ending


# --------------------------------------------------- printers and slots


def fitting_printers(printers, model):
    """Those of Bambuddy's printers that the file was sliced for."""
    wanted = model_id(model)
    return [p for p in printers
            if wanted and model_id(p.get("model")) == wanted]


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def other_nozzle(plate, status):
    """The nozzle the printer reports when the file is for another one."""
    nozzles = status.get("nozzles") or [{}]
    fitted = _number(nozzles[0].get("nozzle_diameter"))
    wanted = _number(plate["nozzle"])
    return f"{fitted:g}" if fitted and wanted and fitted != wanted else ""


def slots(status):
    """Every place a filament can come from, as Bambuddy reports them:
    {id: Bambuddy's number, label, material, colour, holds}."""
    units = [u for u in status.get("ams") or [] if u.get("tray")]
    found = []
    for number, unit in enumerate(units, 1):
        kind, trays = unit.get("ams_type"), unit["tray"]
        for tray in trays:
            if kind == _AMS_HT or unit["id"] >= 128:
                tray_id = unit["id"]
            else:
                tray_id = (_FIRST_SLOT.get(kind, unit["id"] * 4)
                           + tray["id"])
            label = f"AMS slot {tray['id'] + 1}"
            if len(units) > 1:
                label = f"AMS {number}, slot {tray['id'] + 1}"
            found.append(_place(tray_id, label, tray))
    outside = status.get("vt_tray") or [{"id": EXTERNAL}]
    for number, tray in enumerate(outside, 1):
        label = "External spool"
        if len(outside) > 1:
            label += f" {number}"
        found.append(_place(tray.get("id", EXTERNAL), label, tray, True))
    return found


def _place(tray_id, label, tray, external=False):
    material = tray.get("tray_type") or ""
    colour = tray.get("tray_color") or ""
    exists = tray.get("exists")
    if not external and (exists is False or
                         (exists is None and tray.get("state") == 9)):
        material, holds = "", "empty"
    elif material:
        holds = spool_words(material, colour)
    elif external:
        holds = "Bambuddy does not know what is on it"
    else:
        holds = "Bambuddy does not know what is in it"
    return {"id": tray_id, "label": label, "holds": holds,
            "external": external, "material": material,
            "colour": colour if material else ""}


def compare(filament, place):
    """What is different in that place, in words; "" if nothing is."""
    if not place["material"]:
        return ""
    if place["material"].upper() != filament["material"].upper():
        return "different material"
    a, b = _rgb(filament["colour"]), _rgb(place["colour"])
    if a is None or b is None:
        return "same material"
    away = _distance(a, b)
    if away <= 40:
        return "same material and colour"
    return ("same material, similar colour" if away <= 90
            else "same material, different colour")


def suggest(filaments, places):
    """{filament's slot in the file: place id}, by material and then by
    colour, no place twice. A filament without a match is left out."""
    pairs = []
    for f in filaments:
        for place in places:
            if (not place["material"]
                    or place["material"].upper() != f["material"].upper()):
                continue
            a, b = _rgb(f["colour"]), _rgb(place["colour"])
            away = _distance(a, b) if a and b else 1000
            # What is on the external holder is what someone last typed in.
            pairs.append((place["external"], away, f["slot"], place["id"]))
    chosen = {}
    for _external, _away, slot, place_id in sorted(pairs):
        if slot not in chosen and place_id not in chosen.values():
            chosen[slot] = place_id
    return chosen


def ams_mapping(chosen):
    """Bambuddy's list: the place for filament 1, 2, ...; -1 is unused."""
    return [chosen.get(slot, -1) for slot in range(1, max(chosen) + 1)]


def file_stem(project_path, plate):
    """The project's name, with the plate when only one was sliced."""
    return Path(project_path).stem + (f"-plate-{plate}" if plate else "")
