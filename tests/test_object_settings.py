"""Tests for per-object setting overrides.

Ground truth is the committed specimen (in testdata):
cane-per-object-overrides-saved-from-bambu-studio.3mf,
saved from real Bambu Studio 2.8 on 2026-08-27 with three overrides set
through the GUI: sparse infill 33% (plus the skeleton/skin companion
keys Studio writes with it), wall loops 5, supports enabled - all on
object id 2.
"""

import importlib.util
import json
import re
import shutil
import struct
import sys
import unittest
import zipfile

import support
import edit_bambu_3mf as engine
import newjob
import orca_engine
import webui
from slicer_project import ProjectError
from support import ProjectSession

SPECIMEN = (support.REPO_ROOT / "testdata"
            / "cane-per-object-overrides-saved-from-bambu-studio.3mf")

SCRIPTS = support.REPO_ROOT / "scripts"
ORCA = json.loads((support.APP_DIR / "orca_object_settings.json")
                  .read_text(encoding="utf-8"))


def script(name):
    sys.path.insert(0, str(SCRIPTS))
    try:
        spec = importlib.util.spec_from_file_location(
            name, SCRIPTS / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(SCRIPTS))


ITEM_LINE = ('<item objectid="2" '
             'p:UUID="00000002-b1ec-4553-aec9-835e5b724bb4" '
             'transform="1 0 0 0 1 0 0 0 1 165 160 38.4231987" '
             'printable="1"/>')


class SpecimenCase(unittest.TestCase):
    """Base: sandbox copies of the specimen and the plain test project."""

    def setUp(self):
        self.sandbox = support.make_sandbox()
        self.addCleanup(shutil.rmtree, self.sandbox, ignore_errors=True)
        self.specimen = self.sandbox / "specimen.3mf"
        shutil.copy2(SPECIMEN, self.specimen)
        self.plain = support.copy_test_project(self.sandbox)


class ReadingTests(SpecimenCase):

    def test_the_specimen_overrides_read_exactly_as_studio_wrote_them(self):
        s = ProjectSession(self.specimen)
        self.assertEqual(s.object_overrides("2"), {
            "enable_support": "1",
            "sparse_infill_density": "33%",
            "skeleton_infill_density": "33%",
            "skin_infill_density": "33%",
            "wall_loops": "5",
        })
        # name and extruder are structure, never overrides.
        obj = s.objects()[0]
        self.assertEqual(obj["name"], "cane.stl")
        self.assertEqual(obj["extruder"], "1")

    def test_a_plain_project_has_no_overrides(self):
        s = ProjectSession(self.plain)
        self.assertEqual(s.object_overrides("2"), {})


class StagingTests(SpecimenCase):

    def test_stage_change_and_effective_overlay(self):
        s = ProjectSession(self.specimen)
        self.assertTrue(s.stage_object_setting("2", "wall_loops", "4"))
        self.assertEqual(s.effective_object_overrides("2")["wall_loops"],
                         "4")
        self.assertEqual(s.object_overrides("2")["wall_loops"], "5",
                         "staging must not touch the loaded state")
        # Back to the saved value clears the staged change.
        self.assertFalse(s.stage_object_setting("2", "wall_loops", "5"))
        self.assertEqual(s.pending, [])

    def test_same_value_is_a_noop(self):
        s = ProjectSession(self.specimen)
        self.assertFalse(s.stage_object_setting("2", "wall_loops", "5"))

    def test_unknown_key_and_list_key_are_refused(self):
        s = ProjectSession(self.plain)
        with self.assertRaises(ProjectError):
            s.stage_object_setting("2", "no_such_key", "1")
        with self.assertRaises(ProjectError):
            s.stage_object_setting("2", "nozzle_temperature", "220")

    def test_unknown_object_is_refused(self):
        s = ProjectSession(self.plain)
        with self.assertRaises(ProjectError):
            s.stage_object_setting("99", "wall_loops", "3")

    def test_stage_remove_and_remove_of_absent_key(self):
        s = ProjectSession(self.specimen)
        self.assertTrue(s.stage_object_setting("2", "wall_loops", None))
        self.assertNotIn("wall_loops", s.effective_object_overrides("2"))
        self.assertFalse(s.stage_object_setting("2", "brim_type", None),
                         "removing an override that is not set is a noop")


class SaveTests(SpecimenCase):

    def test_new_override_saves_without_touching_globals(self):
        s = ProjectSession(self.plain)
        diff_before = list(s.settings["different_settings_to_system"])
        self.assertTrue(s.stage_object_setting("2", "wall_loops", "7"))
        lines = s.save()
        self.assertIn("Saved and verified", lines[0])
        fresh = ProjectSession(self.plain)
        self.assertEqual(fresh.object_overrides("2")["wall_loops"], "7")
        self.assertEqual(fresh.settings["wall_loops"], "2",
                         "the global value must be untouched")
        self.assertEqual(fresh.settings["different_settings_to_system"],
                         diff_before,
                         "object overrides never enter the preset-diff "
                         "bookkeeping")
        # The written line matches Studio's own format, in the object
        # block right after the name metadata.
        ms = engine.load_entries(self.plain)[
            engine.MODEL_SETTINGS_ENTRY].decode("utf-8")
        self.assertRegex(ms, re.compile(
            r'<object id="2">\s*<metadata key="name" value="[^"]*"/>'
            r'\s*<metadata key="wall_loops" value="7"/>', re.S))

    def test_changing_an_existing_override_saves(self):
        s = ProjectSession(self.specimen)
        s.stage_object_setting("2", "wall_loops", "4")
        s.save()
        fresh = ProjectSession(self.specimen)
        overrides = fresh.object_overrides("2")
        self.assertEqual(overrides["wall_loops"], "4")
        self.assertEqual(overrides["sparse_infill_density"], "33%",
                         "other overrides must be untouched")

    def test_removing_an_override_saves(self):
        s = ProjectSession(self.specimen)
        s.stage_object_setting("2", "sparse_infill_density", None)
        s.save()
        fresh = ProjectSession(self.specimen)
        overrides = fresh.object_overrides("2")
        self.assertNotIn("sparse_infill_density", overrides)
        self.assertEqual(overrides["skeleton_infill_density"], "33%",
                         "the session removes only the named key - "
                         "companions are the server layer's job")
        self.assertEqual(overrides["wall_loops"], "5")

    def test_override_on_an_object_without_a_settings_block(self):
        # Externally assembled projects can have build items with no
        # model_settings block at all - a minimal block gets created.
        entries = engine.load_entries(self.plain)
        model = entries[engine.MODEL_ENTRY].decode("utf-8")
        model = model.replace(
            ITEM_LINE,
            ITEM_LINE + "\n  "
            + ITEM_LINE.replace('objectid="2"', 'objectid="3"')
                       .replace("00000002", "00000003"))
        entries[engine.MODEL_ENTRY] = model.encode("utf-8")
        engine.save_entries(self.plain, entries)

        s = ProjectSession(self.plain)
        self.assertTrue(s.stage_object_setting("3", "enable_support", "1"))
        s.save()
        fresh = ProjectSession(self.plain)
        self.assertEqual(fresh.object_overrides("3"),
                         {"enable_support": "1"})
        self.assertEqual(fresh.object_overrides("2"), {},
                         "the existing object must be untouched")


class SpeedTests(SpecimenCase):
    """Speeds are lists in the project, one value for each kind of nozzle.
    The plain project's printer, an H2C, has five."""

    def saved(self, key):
        ms = engine.load_entries(self.plain)[
            engine.MODEL_SETTINGS_ENTRY].decode("utf-8")
        return re.findall(rf'key="{key}" value="([^"]*)"', ms)

    def test_one_value_is_saved_for_every_kind_of_nozzle(self):
        s = ProjectSession(self.plain)
        self.assertEqual(len(s.settings["outer_wall_speed"]), 5)
        self.assertTrue(s.stage_object_setting("2", "outer_wall_speed", "60"))
        self.assertEqual(s.effective_object_overrides("2"),
                         {"outer_wall_speed": "60"})
        s.save()
        self.assertEqual(self.saved("outer_wall_speed"), ["60,60,60,60,60"])
        fresh = ProjectSession(self.plain)
        self.assertEqual(fresh.object_overrides("2"),
                         {"outer_wall_speed": "60"})
        self.assertEqual(fresh.settings["outer_wall_speed"],
                         s.settings["outer_wall_speed"])
        self.assertFalse(fresh.stage_object_setting(
            "2", "outer_wall_speed", "60"), "nothing changed")

    def test_a_value_for_each_kind_of_nozzle(self):
        s = ProjectSession(self.plain)
        s.stage_object_setting("2", "outer_wall_speed", "60, 90,90,60,90")
        s.save()
        self.assertEqual(self.saved("outer_wall_speed"), ["60,90,90,60,90"])
        self.assertEqual(ProjectSession(self.plain).object_overrides("2"),
                         {"outer_wall_speed": "60,90,90,60,90"})

    def test_a_wrong_number_of_values_and_words_are_refused(self):
        s = ProjectSession(self.plain)
        for value in ("60,90", "fast", "", "60,,90,60,90"):
            with self.subTest(value=value), self.assertRaises(ProjectError):
                s.stage_object_setting("2", "outer_wall_speed", value)
        self.assertEqual(s.pending, [])

    def test_only_what_orcaslicer_reads_from_an_object(self):
        s = ProjectSession(self.plain)
        for key in ("nozzle_temperature", "filament_max_volumetric_speed",
                    "travel_speed", "initial_layer_speed", "skirt_loops",
                    "print_extruder_id", "machine_max_speed_x",
                    "printer_notes"):
            with self.subTest(key=key):
                self.assertIn(key, s.settings)
                self.assertFalse(s.can_be_own(key))
                with self.assertRaises(ProjectError):
                    s.stage_object_setting("2", key, "1")
        for key in ("outer_wall_speed", "default_acceleration",
                    "wall_loops", "support_type"):
            self.assertTrue(s.can_be_own(key), key)

    def test_the_page_offers_speeds_and_finds_the_rest(self):
        s = ProjectSession(self.plain)
        html = webui.render_object_page(s, "2", q="acceleration")
        for key in s.catalog.OBJECT_SPEED_KEYS + ("outer_wall_acceleration",):
            self.assertIn(f'name="obj__{key}"', html)
        self.assertIn("These do not change the first layer.", html)
        self.assertNotIn('name="obj__travel_speed"', html)
        # The H2C's nozzles differ, so the field holds a value for each.
        self.assertIn('value="' + ",".join(s.settings["outer_wall_speed"]),
                      html)
        self.assertIn("One value alone counts for all of them.", html)

    def test_the_list_is_that_of_the_orcaslicer_we_install(self):
        self.assertEqual(
            ORCA["version"], script("install_orca_linux").VERSION,
            "run scripts/read_orca_object_settings.py for the new OrcaSlicer")

    def test_the_way_orcaslicer_declares_them(self):
        self.assertEqual(script("read_orca_object_settings").read("""
PRINT_CONFIG_CLASS_DEFINE(
    PrintObjectConfig,

    ((ConfigOptionFloat,   brim_width)) // a note
    //((ConfigOptionBool,  gone))
)
PRINT_CONFIG_CLASS_DEFINE(
    PrintRegionConfig,
    ((ConfigOptionFloatsNullable, outer_wall_speed))
    )
PRINT_CONFIG_CLASS_DEFINE(
    MachineEnvelopeConfig,
    ((ConfigOptionFloats, machine_max_speed_x))
)
"""), ["brim_width", "outer_wall_speed"])


@unittest.skipUnless(support.real_orca_exe(), "OrcaSlicer not installed")
class RealSpeedTests(unittest.TestCase):
    """The real OrcaSlicer prints only the one object at its own speed."""

    def speeds(self, printer):
        """{object number in the G-code: {speeds of its outer walls}}"""
        sandbox = support.make_sandbox()
        self.addCleanup(shutil.rmtree, sandbox, ignore_errors=True)
        exe = support.real_orca_exe()
        models = []
        corner = [(x, y, z) for x in (0, 40) for y in (0, 40) for z in (0, 2)]
        faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6),
                 (0, 2, 6, 4), (1, 5, 7, 3)]
        triangles = [t for a, b, c, d in faces for t in ((a, b, c), (a, c, d))]
        for name in ("slow.stl", "normal.stl"):
            models.append(sandbox / name)
            models[-1].write_bytes(
                bytes(80) + struct.pack("<I", 12) + b"".join(
                    struct.pack("<12fH", 0, 0, 0, *corner[a], *corner[b],
                                *corner[c], 0) for a, b, c in triangles))
        project = sandbox / "two.3mf"
        newjob.create_from_presets(exe, printer, models, project)
        session = ProjectSession(project)
        slow = next(o["id"] for o in session.objects()
                    if o["name"] == "slow.stl")
        session.stage_object_setting(slow, "outer_wall_speed", "31")
        session.save()
        job = orca_engine.SliceJob(exe, project)
        job.wait(600)
        self.assertEqual(job.status, "done", msg=str(job.report))
        with zipfile.ZipFile(job.output_file()) as z:
            gcode = z.read("Metadata/plate_1.gcode").decode("utf-8")
        found, layer, thing, wall, speed = {}, 0, None, False, 0
        for line in gcode.splitlines():
            start = re.match(r"; start printing object, unique label id: "
                             r"(\d+)", line)
            feed = re.match(r"G[123] .*\bF([\d.]+)", line)
            if line.startswith("; CHANGE_LAYER"):
                layer += 1
            elif start:
                thing = start[1]
            elif line.startswith("; FEATURE:"):
                wall = "Outer wall" in line
            if feed:
                speed = round(float(feed[1]) / 60)
            if (layer > 1 and wall and thing
                    and re.match(r"G[123] X.* E\.?\d", line)):
                found.setdefault(thing, set()).add(speed)
        return sorted(map(max, found.values())), session

    def test_one_value_for_the_nozzle(self):
        speeds, session = self.speeds("Bambu Lab A1 mini 0.4 nozzle")
        self.assertEqual(len(session.settings["outer_wall_speed"]), 1)
        self.assertEqual(speeds, [31, 200])

    def test_two_kinds_of_nozzle(self):
        speeds, session = self.speeds("Bambu Lab X1 Carbon 0.4 nozzle")
        self.assertEqual(len(session.settings["outer_wall_speed"]), 2)
        self.assertEqual(speeds, [31, 200])


if __name__ == "__main__":
    unittest.main()
