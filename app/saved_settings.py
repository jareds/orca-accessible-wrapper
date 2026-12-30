"""saved_settings.py - print settings the user saved under a name.

Called "saved settings" on screen, because "preset" already means
OrcaSlicer's own. An entry belongs to one printer and nozzle and holds:

    id          never changes, also when the name does
    name        what the user called it
    printer     OrcaSlicer's name of the printer
    process     the print profile
    filaments   the filament presets, one for each filament
    bed_type    the build plate type, or ""
    changes     {setting: value} for what differs from those presets

Not in it: settings of single objects, and what else belongs to the
models, such as positions and pauses. A project keeps its own copy of all
values, so changing an entry never changes a project made with it.

The entries are in saved-settings.json beside the configuration.
"""

import json
import os
import uuid

import config_store
import orca_presets
from slicer_project import ProjectError, ProjectSession

# Names and bookkeeping in a project, which the presets bring along.
_NOT_SETTINGS = orca_presets.META_KEYS | {
    "different_settings_to_system", "inherits_group", "filament_ids",
    "print_compatible_printers", ProjectSession.BED_TYPE_KEY,
    *ProjectSession.PLACE_KEYS}


def _path():
    return config_store.CONFIG_PATH.with_name("saved-settings.json")


def load():
    """Every entry. A file that cannot be read is an error, never an empty
    list: the next save would replace it."""
    try:
        text = _path().read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as e:
        raise ProjectError(f"Your saved settings could not be read ({e}).")
    try:
        entries = json.loads(text)["saved"]
        for entry in entries:
            entry["id"], entry["name"], entry["printer"], entry["process"]
            list(entry["filaments"]), dict(entry["changes"])
        return entries
    except (ValueError, KeyError, TypeError):
        raise ProjectError(
            f"Your saved settings could not be read: {_path()} is damaged. "
            "It was left as it is.")


def _store(entries):
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Written beside it first, so that a failure cannot lose the old file.
    new = path.with_name(path.name + ".new")
    try:
        new.write_text(json.dumps({"saved": entries}, indent=1,
                                  ensure_ascii=False), encoding="utf-8")
        os.replace(new, path)
    except OSError as e:
        raise ProjectError(f"The settings could not be saved ({e}).")


def by_id(entry_id):
    return next((e for e in load() if e["id"] == entry_id), None)


def find(printer, name):
    """The entry of this name for a printer. Upper and lower case count as
    the same: they sound the same."""
    return next((e for e in load() if e["printer"] == printer
                 and e["name"].casefold() == name.casefold()), None)


def capture(session):
    """What would be saved from an open project, as an entry without a name.
    Changes that are staged but not saved in the project count too."""
    settings, changed = session.settings_with_staged()
    exe = session.slicer_exe
    entry = {
        "printer": settings.get("printer_settings_id") or "",
        "process": settings.get("print_settings_id") or "",
        "filaments": list(settings.get("filament_settings_id") or []),
        "bed_type": settings.get(session.BED_TYPE_KEY) or "",
        "changes": {key: settings[key] for key in sorted(changed)
                    if key in settings and key not in _NOT_SETTINGS},
    }
    for scope, names in (("machine", [entry["printer"]]),
                         ("process", [entry["process"]]),
                         ("filament", entry["filaments"] or [""])):
        for name in names:
            try:
                orca_presets.resolve_preset(exe, scope, name)
            except orca_presets.ProfileError as e:
                raise ProjectError(
                    "The settings of this project cannot be saved, because "
                    f"a new project could not be made with them: {e} Choose "
                    "another one on the Printer and presets tab first.")
    return entry


def save(session, name, replace=False):
    """Save the project's settings under a name; returns the entry."""
    name = " ".join(name.split())
    if not name:
        raise ProjectError("Type a name for the settings first.")
    entry = capture(session)
    old = find(entry["printer"], name)
    if old and not replace:
        raise ProjectError(f"You already have saved settings called "
                           f"{old['name']} for this printer.")
    entry = {"id": old["id"] if old else uuid.uuid4().hex, "name": name,
             **entry}
    entries = load()
    if old:
        entries = [entry if e["id"] == old["id"] else e for e in entries]
    else:
        entries.append(entry)
    _store(entries)
    return entry


def rename(entry_id, name):
    """Give an entry another name; returns (the old name, the entry)."""
    name = " ".join(name.split())
    entries = load()
    entry = next((e for e in entries if e["id"] == entry_id), None)
    if entry is None:
        raise ProjectError("Those saved settings do not exist any more.")
    if not name:
        raise ProjectError("Type a name for the settings first.")
    taken = find(entry["printer"], name)
    if taken and taken["id"] != entry_id:
        raise ProjectError(f"You already have saved settings called "
                           f"{taken['name']} for this printer.")
    old, entry["name"] = entry["name"], name
    _store(entries)
    return old, entry


def delete(entry_id):
    """Returns the deleted entry, or None when it was gone already."""
    entries = load()
    entry = next((e for e in entries if e["id"] == entry_id), None)
    if entry:
        _store([e for e in entries if e is not entry])
    return entry


def apply_changes(session, entry):
    """Stage the changed settings and the build plate of an entry on a
    project that has its presets already. Returns the settings that this
    project does not have, or has in another form."""
    left_out = []
    wanted = dict(entry["changes"])
    if entry.get("bed_type"):
        wanted[session.BED_TYPE_KEY] = entry["bed_type"]
    for key, value in wanted.items():
        try:
            session.stage_setting(key, value)
        except ProjectError:
            left_out.append(key)
    return left_out
