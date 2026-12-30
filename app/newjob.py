"""newjob.py - build a project from a model file, without OrcaSlicer's
window.

Two ways:

- From presets, for a new project: the printer's own default print
  profile and filament (orca_presets.default_presets), or those of the
  user's saved settings (saved_settings.py), are written out fully
  resolved, and the engine builds the project from them
  (--load-settings, --load-filaments). It wants the header keys
  type, name, from, instantiation and compatible_printers in each file,
  and leaves the model half in the bed, so it is set down afterwards.
- From the open project (the "donor"), when a model is added to it. Given
  a project first and model files after it, `--allow-newer-file --arrange
  1 --export-3mf out.3mf donor.3mf model.stl` writes a new project with
  the donor's settings.

About the second way:

- A donor stripped to ZERO objects is refused by the engine's parser,
  so the donor keeps its objects through the merge and Orca-Accessible-Wrapper
  removes them afterwards, leaving only the new model.
- The donor's objects are recognised by NAME, never by object id.
  The engine renumbers objects when it writes the merged file, and
  the order is not fixed: with some donors the new model comes out
  as id 2 and the donor's object as id 4 (found 2026-11-09 after a
  user reported old objects reappearing in new projects - removing
  the donor's old ids had deleted the new model instead). So a
  private copy of the donor gets every object renamed to a marker
  first; names survive the merge, and exactly the marked objects
  are removed afterwards. A count that does not match stops the
  build with a plain message instead of opening a wrong project.

"""

import json
import shutil
import subprocess
import re
import tempfile
import unicodedata
import zipfile
from pathlib import Path

import build_job
import geometry
import orca_engine
import orca_presets
import saved_settings
import settings_catalog
import step_mesh
import uploads
from slicer_project import ProjectError, ProjectSession
import edit_bambu_3mf as engine  # noqa: E402 (slicer_project adds tools/)

# Model formats OrcaSlicer's importer takes; STL is the proven one.
MODEL_SUFFIXES = {".stl", ".step", ".stp", ".obj"}

# As long as a slice may take (orca_engine.TIMEOUT_S): importing a model
# of tens of millions of triangles alone takes minutes.
MERGE_TIMEOUT_S = 60 * 60

# How often a merge that crashed without any result is run again.
MERGE_ATTEMPTS = 4

# The name every donor object carries through the merge (see the
# module notes): unusual enough that no real model is called this.
DONOR_MARKER = "orca-accessible-wrapper-donor-object-"


def remove_objects(project_path, objectids):
    """Surgically remove objects from a project (at least one must stay).

    Drops, for each id: the object definition and build item in
    3D/3dmodel.model, the per-object block and plate model_instance in
    Metadata/model_settings.config, and any 3D/Objects mesh file no
    remaining object references (plus its relationship entry).
    """
    ids = {str(i) for i in objectids}
    entries = engine.load_entries(project_path)

    model = entries[engine.MODEL_ENTRY].decode("utf-8")
    removed_paths = set()
    for oid in ids:
        pattern = (r"[ \t]*<object id=\"" + re.escape(oid)
                   + r"\"[^>]*>.*?</object>\n?")
        block = re.search(pattern, model, re.S)
        if block:
            removed_paths.update(re.findall(r'p:path="([^"]+)"',
                                            block.group(0)))
            model = model[:block.start()] + model[block.end():]
        model = re.sub(r"[ \t]*<item objectid=\"" + re.escape(oid)
                       + r"\"[^>]*/>\n?", "", model)
    # A mesh file stays if any remaining object still references it.
    still_used = set(re.findall(r'p:path="([^"]+)"', model))
    entries[engine.MODEL_ENTRY] = model.encode("utf-8")

    ms = entries[engine.MODEL_SETTINGS_ENTRY].decode("utf-8")
    for oid in ids:
        ms = re.sub(r"[ \t]*<object id=\"" + re.escape(oid)
                    + r"\"[^>]*>.*?</object>\n?", "", ms, flags=re.S)
        ms = re.sub(r"[ \t]*<model_instance>\s*<metadata key=\"object_id\""
                    r" value=\"" + re.escape(oid)
                    + r"\"/>.*?</model_instance>\n?", "", ms, flags=re.S)
        # The assemble block references objects too; a dangling
        # assemble_item makes the engine refuse the whole file with
        # -6 "can not be parsed" (found the hard way, 2026-08-31).
        ms = re.sub(r"[ \t]*<assemble_item object_id=\""
                    + re.escape(oid) + r"\"[^>]*/>\n?", "", ms)
    entries[engine.MODEL_SETTINGS_ENTRY] = ms.encode("utf-8")

    for path in removed_paths - still_used:
        entry = path.lstrip("/")
        if entry in entries:
            del entries[entry]
        rels = "3D/_rels/3dmodel.model.rels"
        if rels in entries:
            r = entries[rels].decode("utf-8")
            r = re.sub(r"[ \t]*<Relationship [^>]*Target=\""
                       + re.escape(path) + r"\"[^>]*/>\n?", "", r)
            entries[rels] = r.encode("utf-8")

    engine.save_entries(project_path, entries)


def mark_objects(project_path):
    """Rename every object in a project to DONOR_MARKER + its id.

    Works on the object-level name in Metadata/model_settings.config
    (the name OrcaSlicer and this app show); an object without one gets
    one. Returns how many objects were marked.
    """
    entries = engine.load_entries(project_path)
    ms = entries[engine.MODEL_SETTINGS_ENTRY].decode("utf-8")
    count = 0

    def mark(block):
        nonlocal count
        count += 1
        text, oid = block.group(0), block.group(1)
        marked = f'<metadata key="name" value="{DONOR_MARKER}{oid}"/>'
        head = re.match(r'<object id="[^"]*"[^>]*>', text)
        body = text[head.end():]
        # The object's own name comes before its first part; the parts
        # carry names too, and those stay as they are.
        first_part = body.find("<part ")
        own = body if first_part < 0 else body[:first_part]
        rest = "" if first_part < 0 else body[first_part:]
        named = re.sub(r'<metadata key="name" value="[^"]*"/>', marked,
                       own, count=1)
        if named == own:
            named = "\n    " + marked + own
        return head.group(0) + named + rest

    ms = re.sub(r'<object id="([^"]+)"[^>]*>.*?</object>', mark, ms,
                flags=re.S)
    entries[engine.MODEL_SETTINGS_ENTRY] = ms.encode("utf-8")
    engine.save_entries(project_path, entries)
    return count


def create_project(exe, donor_path, model_paths, target_path):
    """Create target_path from the models, on the donor's settings.

    Returns plain-language notes about what happened. Raises
    ProjectError with the engine's own message when the merge fails.
    """
    donor_path = Path(donor_path)
    target_path = Path(target_path)
    models = [Path(m) for m in model_paths]

    staging = Path(tempfile.mkdtemp(prefix="orca-accessible-wrapper-newjob-"))
    try:
        # A private, marked copy of the donor: the user's project is
        # never touched, and its objects are recognisable after the
        # merge whatever ids the engine gives them.
        build_job.stage("Preparing the settings of "
                        f"{donor_path.name}.")
        marked_donor = staging / "donor.3mf"
        shutil.copy2(donor_path, marked_donor)
        donor_count = mark_objects(marked_donor)
        # Marking must find every object, or the old project's objects
        # come back unrecognised as part of the new one (an Orca 2.5
        # object block Orca-Accessible-Wrapper did not read, 2026-12-22).
        in_donor = len(ProjectSession(donor_path).objects())
        if donor_count != in_donor:
            raise ProjectError(
                f"Orca-Accessible-Wrapper could read only {donor_count} of the "
                f"{in_donor} objects in {donor_path.name}, so it cannot "
                "build on that project safely. Move it out of the "
                "projects folder to start from OrcaSlicer's own presets "
                "instead, and please report it.")

        # The engine's command line refuses every STEP file (see
        # step_mesh), so STEP models go in as Orca-Accessible-Wrapper's own mesh.
        if any(step_mesh.is_step(m) for m in models):
            build_job.stage("Turning the STEP file into a mesh the "
                            "slicer's engine can read.")
        engine_models = step_mesh.meshable_models(models, staging)

        out_name = "new-project.3mf"
        cmd = build_merge_command(exe, marked_donor, engine_models,
                                  out_name)
        result = None
        for attempt in range(1, MERGE_ATTEMPTS + 1):
            build_job.stage(
                "The slicer's engine is reading the model and building "
                "the project." if attempt == 1 else
                "The slicer's engine stopped unexpectedly, which it "
                f"sometimes does; trying again (attempt {attempt} of "
                f"{MERGE_ATTEMPTS}).")
            for leftover in (out_name, "result.json"):
                (staging / leftover).unlink(missing_ok=True)
            try:
                proc = build_job.run(cmd, cwd=str(staging),
                                     timeout=MERGE_TIMEOUT_S,
                                     stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL,
                                     stdin=subprocess.DEVNULL)
            except subprocess.TimeoutExpired:
                raise ProjectError(
                    "The slicer engine was still building the project "
                    f"after {MERGE_TIMEOUT_S // 60} minutes and was "
                    "stopped. A very detailed model can be too big to "
                    "build; one with fewer triangles builds faster.")
            except OSError as e:
                raise ProjectError(
                    f"The slicer engine could not be started ({e}). "
                    "Check the slicer path on the Settings page.")
            # A result.json tells how it went. None at all, with a non-zero
            # exit code, means the engine crashed before its end; the
            # very same command then usually works, so it is run again.
            try:
                result = json.loads((staging / "result.json")
                                    .read_text(encoding="utf-8"))
                break
            except (OSError, ValueError):
                result = None
            # A successful build writes no result.json (2.5.4,
            # 2026-12-22): a clean exit with the project file is it.
            if proc.returncode == 0 and (staging / out_name).is_file():
                result = {"return_code": 0}
                break
            # Windows gets no result.json for a failure either, but the
            # exit code of one that OrcaSlicer reports is known. Trying
            # again would not help.
            reason = orca_engine.exit_reason(proc.returncode)
            if reason:
                result = {"return_code": proc.returncode,
                          "error_string": reason}
                break
        if result is None:
            raise ProjectError(
                "The slicer engine stopped unexpectedly "
                f"{MERGE_ATTEMPTS} times in a row while building the "
                "project, without saying why. Try again; if it keeps "
                "happening, open the model in OrcaSlicer to see whether "
                "it can be read there.")
        if result.get("return_code") != 0:
            raise ProjectError(
                "The slicer engine could not build the project. Its "
                f"own message: {result.get('error_string')}")
        made = staging / out_name
        if not made.is_file():
            raise ProjectError(
                "The slicer engine reported success but wrote no "
                "project file. Try again.")

        build_job.stage("Checking the built project.")
        donor_ids = [o["id"] for o in ProjectSession(made).objects()
                     if o["name"].startswith(DONOR_MARKER)]
        if len(donor_ids) != donor_count:
            raise ProjectError(
                "The slicer engine changed the old project's objects "
                f"while building ({donor_count} went in, "
                f"{len(donor_ids)} came out recognisable), so "
                "Orca-Accessible-Wrapper cannot tell them apart from your model "
                "and stopped rather than open a mixed project. Move "
                f"{donor_path.name} out of the projects folder to start "
                "from OrcaSlicer's own presets instead, and please "
                "report it.")
        remove_objects(made, donor_ids)

        # The merge leaves a centred model that nearly fills the plate
        # on NO plate (169 mm case, A1 mini, reproduced 2026-11-12):
        # plate 1 then reads as empty and the job cannot be sliced or
        # sent. Record it on the plate it stands on.
        session = ProjectSession(made)
        if session.unplaced_objects():
            session.place_unplaced_objects(keep_backup=False)

        # Prove the result opens before it reaches the projects folder.
        session = ProjectSession(made)
        if not session.objects():
            raise ProjectError(
                "The created project ended up without any object - "
                "the model file may not be importable. The engine "
                "accepts STL, STEP and OBJ files.")
        shutil.move(str(made), str(target_path))
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    notes = [f"Created {target_path.name} from "
             + ", ".join(m.name for m in models)
             + f" with the settings of {donor_path.name} as the "
             "starting point."]

    build_job.stage("Centring the model on the plate.")
    # Centre the new model with the app's own arrange - the engine
    # arranged it AROUND the donor's now-removed objects.
    try:
        session = ProjectSession(target_path, slicer_exe=exe)
        for p in session.plates():
            _staged, arrange_notes = session.stage_arrange(p["id"])
            notes.extend(arrange_notes)
        if session.pending:
            session.save()
    except ProjectError:
        notes.append("The model was left where the engine placed it - "
                     "the Placement tab's Arrange button centres it.")
    return notes


def build_merge_command(exe, donor_path, models, out_name):
    """The CLI invocation (split out so tests can stand in a fake)."""
    return [str(exe), "--allow-newer-file", "--arrange", "1",
            "--export-3mf", out_name, str(donor_path)] \
        + [str(m) for m in models]


def build_from_presets_command(exe, machine_json, process_json,
                               filament_jsons, models, out_name):
    """The CLI invocation (split out so tests can stand in a fake)."""
    return [str(exe), "--load-settings", f"{machine_json};{process_json}",
            "--load-filaments", ";".join(map(str, filament_jsons)),
            "--arrange", "1",
            "--export-3mf", out_name] + [str(m) for m in models]


def _write_preset(folder, exe, scope, name, printer, number=""):
    """One preset, fully resolved, as a file the engine loads."""
    data = orca_presets.resolve_preset(exe, scope, name)
    if not data.get("default_filament_colour", True):
        # An empty list here (Cubicon, 2.5.4) crashes the command line.
        del data["default_filament_colour"]
    data.update({"type": scope, "name": name, "from": "system",
                 "instantiation": "true"})
    if scope == "machine":
        # Without these the built project does not say which printer it
        # is for.
        data.update(orca_presets.preset_meta(
            exe, scope, name, keys=("printer_model", "printer_variant")))
    else:
        data["compatible_printers"] = [printer]
    path = folder / f"{scope}{number}.json"
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")
    return path


# The build plate type OrcaSlicer's command line gives a new project, for
# every printer (2.5.4).
DEFAULT_BED_TYPE = "Cool Plate"


def create_from_presets(exe, printer, model_paths, target_path, saved=None):
    """Create target_path from the models, on OrcaSlicer's own presets
    for this printer or on settings the user saved for it (an entry of
    saved_settings). Returns plain-language notes; raises ProjectError.
    """
    target = Path(target_path)
    models = [Path(m) for m in model_paths]
    if saved:
        process, filaments = saved["process"], saved["filaments"]
    else:
        process, filament = orca_presets.default_presets(exe, printer)
        filaments = [filament] if filament else []
    if not process or not filaments:
        raise ProjectError(
            f"OrcaSlicer has no print profile or no filament for {printer}, "
            "so a project cannot be built for it. Save one project for this "
            "printer from OrcaSlicer into the projects folder first.")
    staging = Path(tempfile.mkdtemp(prefix="orca-accessible-wrapper-newjob-"))
    try:
        try:
            files = [_write_preset(staging, exe, scope, name, printer)
                     for scope, name in (("machine", printer),
                                         ("process", process))]
            filament_files = [
                _write_preset(staging, exe, "filament", name, printer, i + 1)
                for i, name in enumerate(filaments)]
        except orca_presets.ProfileError as e:
            raise ProjectError(str(e))
        if any(step_mesh.is_step(m) for m in models):
            build_job.stage("Turning the STEP file into a mesh the "
                            "slicer's engine can read.")
        engine_models = step_mesh.meshable_models(models, staging)
        out_name = "built.3mf"
        cmd = build_from_presets_command(exe, *files, filament_files,
                                         engine_models, out_name)
        build_job.stage("OrcaSlicer is reading the model and building the "
                        "project.")
        log_path = staging / "engine.log"
        try:
            with open(log_path, "wb") as log:
                # The first line is the command, as in a slice's log.
                log.write((" ".join(cmd) + "\n").encode("utf-8"))
                log.flush()
                proc = build_job.run(
                    cmd, cwd=str(staging), stdout=log,
                    stderr=subprocess.STDOUT, timeout=MERGE_TIMEOUT_S,
                    stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise ProjectError(
                "OrcaSlicer's engine was still building the project after "
                f"{MERGE_TIMEOUT_S // 60} minutes and was stopped. A very "
                "detailed model can be too big to build; one with fewer "
                "triangles builds faster.")
        except (OSError, subprocess.SubprocessError) as e:
            raise ProjectError(
                "OrcaSlicer's engine could not be run to build the project "
                f"({e}). Check the program path in Settings.")
        built = staging / out_name
        if proc.returncode != 0 or not built.is_file():
            reason = orca_engine.failure_reason(
                staging / "result.json", log_path, proc.returncode)
            raise ProjectError(
                f"OrcaSlicer's engine did not build the project: {reason}")
        build_job.stage("Setting the model down on the plate and checking "
                        "the project.")
        entries = engine.load_entries(built)
        entries[engine.MODEL_ENTRY] = set_objects_down(
            entries[engine.MODEL_ENTRY].decode("utf-8"), entries
        ).encode("utf-8")
        # Finished and checked here, so that the projects folder only ever
        # gets a good project, and no backup of a half-made one.
        ready = staging / "ready.3mf"
        engine.save_entries(ready, entries)
        problems = engine.verify(ready, list(entries.keys()))
        left_out = []
        if not problems:
            try:
                session = ProjectSession(ready, slicer_exe=exe)
                if saved:
                    left_out = saved_settings.apply_changes(session, saved)
                    session.save()
            except ProjectError as e:
                problems.append(str(e))
        if problems:
            raise ProjectError("The built project failed its check and was "
                               "not kept: " + "; ".join(problems))
        try:
            out = open(target, "xb")    # never over another file
        except FileExistsError:
            raise ProjectError(
                f"A file called {target.name} appeared in the projects "
                "folder while the project was being built, so the new "
                "project was not kept. Choose another name.")
        except OSError as e:
            raise ProjectError(f"The project could not be written ({e}).")
        try:
            with out, open(ready, "rb") as made:
                shutil.copyfileobj(made, out)
        except OSError as e:
            target.unlink(missing_ok=True)
            raise ProjectError(f"The project could not be written ({e}).")
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    names = ", ".join(m.name for m in models)
    if not saved:
        return [f"Created {target.name} from {names} on OrcaSlicer's own "
                f"presets for {printer} ({process}, {filaments[0]}), "
                "arranged on the plate."]
    notes = [f"Created {target.name} from {names} with your saved settings "
             f"{saved['name']} ({process}, {', '.join(filaments)}), "
             "arranged on the plate."]
    if left_out:
        notes.append(
            "These saved settings could not be used, because the project "
            "does not have them in this form: "
            + ", ".join(map(settings_catalog.label_for, left_out)) + ".")
    return notes


# A block of 10 mm, for a project that is only made for its settings.
_BLOCK_OBJ = """v 0 0 0
v 10 0 0
v 10 10 0
v 0 10 0
v 0 0 10
v 10 0 10
v 10 10 10
v 0 10 10
f 1 3 2
f 1 4 3
f 5 6 7
f 5 7 8
f 1 2 6
f 1 6 5
f 2 3 7
f 2 7 6
f 3 4 8
f 3 8 7
f 4 1 5
f 4 5 8
"""


def use_saved(session, exe, saved):
    """Stage the user's saved settings on an open project. Returns the
    settings that could not be used; raises ProjectError, with nothing
    staged, when they do not fit the project.

    About half of a project's settings are in no preset (brim_type, for
    one), so the presets cannot tell what a changed one goes back to. A
    project that the engine makes from the saved settings can."""
    printer = (session.staged_preset("machine")
               or session.settings.get("printer_settings_id"))
    if printer != saved["printer"]:
        raise ProjectError(
            f"The saved settings {saved['name']} are for "
            f"{saved['printer']}, but this project is for {printer}. "
            "Nothing was changed.")
    have, wanted = session.filament_count(), len(saved["filaments"])
    if have != wanted:
        raise ProjectError(
            f"The saved settings {saved['name']} are for {wanted} "
            f"filament{'s' if wanted != 1 else ''}, but this project has "
            f"{have}. They can only be used on a project with the same "
            "number of filaments. Nothing was changed.")
    folder = Path(tempfile.mkdtemp(prefix="orca-accessible-wrapper-settings-"))
    try:
        block = folder / "block.obj"
        block.write_text(_BLOCK_OBJ, encoding="utf-8")
        made = folder / "made.3mf"
        create_from_presets(exe, printer, [block], made, saved=saved)
        return session.stage_all_settings(
            ProjectSession(made, slicer_exe=exe))
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def set_objects_down(model_xml, entries):
    """Every build item's transform adjusted so its mesh rests on the
    plate (z of the lowest point = 0). Items whose mesh cannot be read
    are left alone."""
    def fix(m):
        objectid = m.group("objectid")
        nums = [float(v) for v in m.group("transform").split()]
        if len(nums) != 12:
            return m.group(0)
        shape = geometry.shape_of_object(model_xml, entries, objectid)
        if not shape:
            return m.group(0)
        low = min(geometry.transform_point(nums, v)[2] for v in shape[0])
        if abs(low) < 0.01:
            return m.group(0)
        nums[11] -= low
        text = " ".join(engine.fmt_num(v) for v in nums)
        return (m.group(0)[:m.start("transform") - m.start()]
                + text + m.group(0)[m.end("transform") - m.start():])
    return engine.ITEM_RE.sub(fix, model_xml)


class NameProblem(ProjectError):
    """The project name cannot be used; the text says why."""


# Not allowed in a file name on Windows or Linux. In words, because a
# screen reader may pass over the characters themselves.
_BAD_IN_NAMES = {
    "/": "slash", "\\": "backslash", ":": "colon", "*": "star",
    "?": "question mark", '"': "double quote", "<": "less than",
    ">": "greater than", "|": "vertical bar"}
# Leaves room for what a backup's name adds.
MAX_NAME_BYTES = 150


def project_target(projects_dir, name):
    """The file a new project of this name is written to. Raises NameProblem
    when the name is missing, taken or no file name. Nothing is changed
    about the name behind the user's back but spaces at its ends and in
    rows, and a .3mf typed with it."""
    name = " ".join(unicodedata.normalize("NFC", name).split())
    if name.lower().endswith(".3mf"):
        name = name[:-4].rstrip()
    if not name:
        raise NameProblem("Type a name for the project.")
    bad = [words for char, words in _BAD_IN_NAMES.items() if char in name]
    if any(unicodedata.category(c) in ("Cc", "Cs") for c in name):
        bad.append("an invisible control character")
    if bad:
        raise NameProblem("A project name cannot contain: "
                          + ", ".join(bad) + ".")
    if uploads.RESERVED.match(name):
        raise NameProblem(f"Windows keeps the name {name} for itself. "
                          "Choose another name.")
    if len(name.encode("utf-8")) > MAX_NAME_BYTES:
        raise NameProblem("The project name is too long. Use a shorter one.")
    # Upper and lower case count as the same: Windows does so too, and they
    # sound the same.
    file_name = f"{name}.3mf"
    folder = Path(projects_dir)
    if folder.is_dir():
        for other in folder.iterdir():
            if other.name.casefold() == file_name.casefold():
                raise NameProblem(f"There is already a project called "
                                  f"{other.stem}. Choose another name.")
    return folder / file_name
