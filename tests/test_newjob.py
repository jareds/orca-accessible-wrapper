"""Tests for newjob - creating a project from a model file (Phase II).

Hermetic tests use the two-object fixture support.add_duplicate_object
builds (the shape the engine's merge produces) and the fake merge
script; the integration test runs the REAL engine end to end - donor +
STL -> created project -> headless slice - because "a CLI-created H2C
project slices" is exactly the claim upstream could silently break
(the -66 class of failure, see the 2026-08-31 log entry).
"""

import json
import shutil
import sys
import unittest
from unittest import mock

import support
import geometry
import orca_engine
import newjob
from slicer_project import ProjectError
from support import ProjectSession


class RemoveObjectsTests(unittest.TestCase):

    def setUp(self):
        self.sandbox = support.make_sandbox()
        self.project = support.copy_test_project(self.sandbox)
        self.orig_id = support.add_duplicate_object(self.project)

    def tearDown(self):
        shutil.rmtree(self.sandbox, ignore_errors=True)

    def test_removes_exactly_the_named_object(self):
        self.assertEqual(len(ProjectSession(self.project).objects()), 2)
        newjob.remove_objects(self.project, [self.orig_id])
        session = ProjectSession(self.project)
        self.assertEqual([o["name"] for o in session.objects()],
                         ["second-model.stl"])
        # The shared mesh file must survive - the duplicate uses it.
        self.assertIsNotNone(session.object_shape(
            session.objects()[0]["id"]))

    def test_unknown_ids_change_nothing(self):
        newjob.remove_objects(self.project, ["99999"])
        self.assertEqual(len(ProjectSession(self.project).objects()), 2)


class ProjectNameTests(unittest.TestCase):

    def setUp(self):
        self.sandbox = support.make_sandbox()
        self.addCleanup(shutil.rmtree, self.sandbox, ignore_errors=True)

    def problem(self, name):
        with self.assertRaises(newjob.NameProblem) as ctx:
            newjob.project_target(self.sandbox, name)
        return str(ctx.exception)

    def test_the_name_is_the_file_name(self):
        for typed, name in (("Vase", "Vase.3mf"), ("Vase.3mf", "Vase.3mf"),
                            ("vase.3MF", "vase.3mf"),
                            ("  A  big vase ", "A big vase.3mf"),
                            ("v1.2 (Jörg's)", "v1.2 (Jörg's).3mf")):
            self.assertEqual(newjob.project_target(self.sandbox, typed),
                             self.sandbox / name)

    def test_a_name_is_needed(self):
        for typed in ("", "   ", ".3mf"):
            self.assertIn("Type a name", self.problem(typed))

    def test_a_taken_name_is_refused_in_any_case(self):
        (self.sandbox / "Vase.3mf").write_bytes(b"x")
        for typed in ("Vase", "vase", "VASE.3mf"):
            self.assertIn("already a project called Vase",
                          self.problem(typed))

    def test_what_no_file_name_can_have_is_named_in_words(self):
        self.assertIn("slash, colon, question mark",
                      self.problem("a/b: what?"))
        self.assertIn("backslash", self.problem("a\\b"))
        self.assertIn("control character", self.problem("a\x07b"))
        self.assertIn("Windows keeps the name", self.problem("con"))
        self.assertIn("too long", self.problem("x" * 200))


class CreateProjectTests(unittest.TestCase):
    """create_project against the fake merge (real removal, real
    arrange, real save pipeline - only the engine call is a stand-in)."""

    def setUp(self):
        self.sandbox = support.make_sandbox()
        self.donor = support.copy_test_project(self.sandbox,
                                               name="donor.3mf")
        # What the engine's merge would hand back: the donor's object
        # (carrying the marker name the marked donor copy gave it) +
        # the new model.
        self.merged = support.copy_test_project(self.sandbox,
                                                name="merged-fixture.3mf")
        newjob.mark_objects(self.merged)
        support.add_duplicate_object(self.merged)
        self.script = support.make_fake_merge(self.sandbox)
        self.model = self.sandbox / "second-model.stl"
        self.model.write_bytes(b"solid fake")
        self._orig = newjob.build_merge_command
        self.behaviour = "success"
        newjob.build_merge_command = (
            lambda exe, donor, models, out:
            [sys.executable, str(self.script), str(self.merged), out,
             self.behaviour])

    def tearDown(self):
        newjob.build_merge_command = self._orig
        shutil.rmtree(self.sandbox, ignore_errors=True)

    def test_creates_a_one_object_project_on_donor_settings(self):
        target = self.sandbox / "created.3mf"
        notes = newjob.create_project("fake.exe", self.donor,
                                      [self.model], target)
        self.assertTrue(target.is_file())
        self.assertIn("Created created.3mf", notes[0])
        session = ProjectSession(target)
        self.assertEqual([o["name"] for o in session.objects()],
                         ["second-model.stl"])
        self.assertEqual(session.settings.get("printer_settings_id"),
                         "Bambu Lab H2C 0.4 nozzle",
                         "the donor's settings are the starting point")
        # The app's own arrange centred the model on the plate.
        o = session.objects()[0]
        plate = session.plate_size()
        self.assertTrue(abs(o["x"] - plate[0] / 2) < 40
                        and abs(o["y"] - plate[1] / 2) < 40,
                        f"expected near plate centre, got {o['x']}, "
                        f"{o['y']}")

    def test_engine_failure_is_quoted_in_plain_words(self):
        self.behaviour = "fail"
        target = self.sandbox / "created.3mf"
        with self.assertRaises(ProjectError) as ctx:
            newjob.create_project("fake.exe", self.donor,
                                  [self.model], target)
        self.assertIn("not found", str(ctx.exception))
        self.assertFalse(target.exists())

    def test_new_model_survives_when_the_engine_swaps_ids(self):
        # The real engine sometimes writes the NEW model under the id
        # the donor's object had (braille plaque donor, 2026-11-09):
        # removing by the donor's old id deleted the new model and
        # kept the old object - the user report. By name it holds.
        merged = support.copy_test_project(self.sandbox,
                                           name="swapped-fixture.3mf")
        donor_id = ProjectSession(self.donor).objects()[0]["id"]
        support.add_duplicate_object(
            merged, new_name=newjob.DONOR_MARKER + donor_id)
        support.rename_object(merged, donor_id, "second-model.stl")
        self.merged = merged
        target = self.sandbox / "created.3mf"
        newjob.create_project("fake.exe", self.donor, [self.model], target)
        objects = ProjectSession(target).objects()
        self.assertEqual([(o["id"], o["name"]) for o in objects],
                         [(donor_id, "second-model.stl")])

    def test_unrecognisable_donor_objects_stop_the_build(self):
        # Nothing carries the marker: Orca-Accessible-Wrapper cannot tell old from
        # new, so it refuses instead of opening a mixed project.
        merged = support.copy_test_project(self.sandbox,
                                           name="unmarked-fixture.3mf")
        support.add_duplicate_object(merged)
        self.merged = merged
        target = self.sandbox / "created.3mf"
        with self.assertRaises(ProjectError) as ctx:
            newjob.create_project("fake.exe", self.donor,
                                  [self.model], target)
        self.assertIn("cannot tell them apart", str(ctx.exception))
        self.assertFalse(target.exists())

    def test_a_model_the_merge_left_on_no_plate_lands_on_plate_one(self):
        # The real engine writes a centred model that nearly fills the
        # plate without plate membership (169 mm case, A1 mini,
        # 2026-11-12); the project then could not be sliced or sent.
        support.drop_membership(self.merged, "102")
        target = self.sandbox / "created.3mf"
        newjob.create_project("fake.exe", self.donor, [self.model], target)
        session = ProjectSession(target)
        self.assertEqual(session.unplaced_objects(), [])
        self.assertEqual(session.plates()[0]["object_ids"], ["102"])

    def test_the_donor_project_itself_is_never_changed(self):
        before = self.donor.read_bytes()
        newjob.create_project("fake.exe", self.donor, [self.model],
                              self.sandbox / "created.3mf")
        self.assertEqual(self.donor.read_bytes(), before)

    def test_an_engine_crash_is_retried(self):
        self.behaviour = "crash-once"
        target = self.sandbox / "created.3mf"
        newjob.create_project("fake.exe", self.donor, [self.model], target)
        self.assertEqual([o["name"] for o in
                          ProjectSession(target).objects()],
                         ["second-model.stl"])

    def test_repeated_crashes_end_in_plain_words(self):
        self.behaviour = "crash"
        target = self.sandbox / "created.3mf"
        with self.assertRaises(ProjectError) as ctx:
            newjob.create_project("fake.exe", self.donor,
                                  [self.model], target)
        self.assertIn(f"{newjob.MERGE_ATTEMPTS} times in a row",
                      str(ctx.exception))
        self.assertFalse(target.exists())

    def test_a_refusal_on_windows_is_named_and_not_retried(self):
        # There a refusal writes no result.json, like a crash.
        refused = mock.Mock(returncode=2 ** 32 - 24)
        with mock.patch.object(newjob.build_job, "run",
                               return_value=refused) as run, \
                self.assertRaises(ProjectError) as ctx:
            newjob.create_project("fake.exe", self.donor, [self.model],
                                  self.sandbox / "created.3mf")
        self.assertEqual(run.call_count, 1)
        self.assertIn("Unsupported 3MF version", str(ctx.exception))

    def test_orcas_merge_without_result_json_succeeds(self):
        # OrcaSlicer 2.5.4 writes the project and exits 0 but writes
        # no result.json; that was read as four crashes in a row.
        self.behaviour = "orca"
        target = self.sandbox / "created.3mf"
        newjob.create_project("fake.exe", self.donor, [self.model], target)
        self.assertEqual([o["name"] for o in
                          ProjectSession(target).objects()],
                         ["second-model.stl"])

    def test_a_donor_whose_objects_cannot_all_be_marked_is_refused(self):
        # Before the merge, not after: unmarked donor objects would come
        # back looking like the user's new model.
        target = self.sandbox / "created.3mf"
        real = newjob.mark_objects
        newjob.mark_objects = lambda path: real(path) - 1
        try:
            with self.assertRaises(ProjectError) as ctx:
                newjob.create_project("fake.exe", self.donor,
                                      [self.model], target)
        finally:
            newjob.mark_objects = real
        self.assertIn("could read only 0 of the 1 objects",
                      str(ctx.exception))
        self.assertFalse(target.exists())


ORCA_25 = (support.TEST_PROJECT.parent / "blind-benchy-and-three-slabs-on-"
           "three-plates-built-by-orcaslicer-2.5.4.3mf")


class Orca25ObjectBlockTests(unittest.TestCase):
    """OrcaSlicer 2.5 writes <object id="2" auto_drop="1"> in
    model_settings.config, where Studio and Orca 2.4 write
    <object id="2">. Read exactly, its objects had no names, could not
    be marked, and every merge brought the donor's objects back."""

    def setUp(self):
        self.sandbox = support.make_sandbox()
        self.addCleanup(shutil.rmtree, self.sandbox, ignore_errors=True)
        self.project = self.sandbox / "orca25.3mf"
        shutil.copy2(ORCA_25, self.project)

    def test_the_specimen_has_the_extra_attribute(self):
        import edit_bambu_3mf as engine
        ms = engine.load_entries(self.project)[
            engine.MODEL_SETTINGS_ENTRY].decode("utf-8")
        self.assertIn('<object id="2" auto_drop="1">', ms)

    def test_names_and_extruders_are_read(self):
        objects = ProjectSession(self.project).objects()
        self.assertEqual(len(objects), 4)
        self.assertNotIn("(unnamed object)", [o["name"] for o in objects])
        self.assertTrue(all(o["extruder"] for o in objects))

    def test_marking_and_removing_find_every_object(self):
        self.assertEqual(newjob.mark_objects(self.project), 4)
        session = ProjectSession(self.project)
        self.assertTrue(all(o["name"].startswith(newjob.DONOR_MARKER)
                            for o in session.objects()))
        ids = [o["id"] for o in session.objects()]
        newjob.remove_objects(self.project, ids[1:])
        import edit_bambu_3mf as engine
        ms = engine.load_entries(self.project)[
            engine.MODEL_SETTINGS_ENTRY].decode("utf-8")
        self.assertEqual(ms.count("<object id="), 1)
        self.assertEqual(len(ProjectSession(self.project).objects()), 1)

    def test_copies_keep_names_and_counts(self):
        s = ProjectSession(self.project)
        first = s.objects()[0]
        s.stage_copy(first["id"], 2)
        s.save()
        names = [o["name"] for o in ProjectSession(self.project).objects()]
        self.assertEqual(len(names), 6)
        self.assertIn(first["name"] + " (copy 2)", names)

    def test_the_engine_reads_names_too(self):
        import edit_bambu_3mf as engine
        ms = engine.load_entries(self.project)[
            engine.MODEL_SETTINGS_ENTRY].decode("utf-8")
        self.assertEqual(len(engine.object_names(ms)), 4)


class FromPresetsTests(unittest.TestCase):
    """The first project for a printer, built on OrcaSlicer's presets."""

    X1C = "Bambu Lab X1 Carbon 0.4 nozzle"

    def setUp(self):
        import edit_bambu_3mf as engine
        self.sandbox = support.make_sandbox()
        self.addCleanup(shutil.rmtree, self.sandbox, ignore_errors=True)
        self.exe = support.make_fake_orca(self.sandbox)
        self.stl = self.sandbox / "blind-benchy.stl"
        self.stl.write_bytes(b"\0" * 84)
        # What the engine exports: the model sunk 20 mm into the bed.
        entries = engine.load_entries(support.ORCA_PROJECT)
        model = entries[engine.MODEL_ENTRY].decode("utf-8")
        item = engine.ITEM_RE.search(model)
        nums = [float(v) for v in item.group("transform").split()]
        nums[11] -= 20
        model = (model[:item.start("transform")]
                 + " ".join(f"{v:g}" for v in nums)
                 + model[item.end("transform"):])
        entries[engine.MODEL_ENTRY] = model.encode("utf-8")
        self.export = self.sandbox / "export.3mf"
        engine.save_entries(self.export, entries)
        self.loaded = {}

    def build(self, script_args=None):
        script = support.make_fake_export(self.sandbox)

        def command(exe, machine, process, filaments, models, out):
            for path in (machine, process, *filaments):
                data = json.loads(path.read_text(encoding="utf-8"))
                self.loaded[data["type"]] = data
            return [sys.executable] + (script_args or
                                       [str(script), out, str(self.export)])
        target = newjob.project_target(self.sandbox, "blind-benchy")
        with mock.patch.object(newjob, "build_from_presets_command", command):
            return target, newjob.create_from_presets(
                self.exe, self.X1C, [self.stl], target)

    def test_the_model_is_set_down_on_the_plate(self):
        target, notes = self.build()
        self.assertIn("OrcaSlicer's own presets", notes[0])
        self.assertIn("0.20mm Standard @BBL X1C", notes[0])
        s = ProjectSession(target)
        oid = s.objects()[0]["id"]
        nums = s.effective_item_nums(oid)
        low = min(geometry.transform_point(nums, v)[2]
                  for v in s.object_shape(oid)[0])
        self.assertAlmostEqual(low, 0.0, places=3)

    def test_the_presets_are_complete_and_name_the_printer(self):
        self.build()
        process = self.loaded["process"]
        self.assertEqual(process["wall_loops"], "2")     # inherited
        self.assertEqual(process["compatible_printers"], [self.X1C])
        self.assertEqual(process["from"], "system")
        self.assertEqual(self.loaded["machine"]["name"], self.X1C)
        self.assertNotIn("inherits", self.loaded["filament"])

    def test_a_failure_quotes_the_engine_and_leaves_nothing(self):
        with self.assertRaises(ProjectError) as ctx:
            self.build(["-c", "print('x is not in range'); "
                              "raise SystemExit(3)"])
        self.assertIn("x is not in range", str(ctx.exception))
        self.assertEqual(list(self.sandbox.glob("blind-benchy*.3mf")), [])

    def test_a_file_that_appeared_meanwhile_is_never_replaced(self):
        real = newjob.set_objects_down

        def late(*args):
            (self.sandbox / "blind-benchy.3mf").write_bytes(b"somebody's")
            return real(*args)
        with mock.patch.object(newjob, "set_objects_down", late):
            with self.assertRaises(ProjectError) as ctx:
                self.build()
        self.assertIn("appeared", str(ctx.exception))
        self.assertEqual((self.sandbox / "blind-benchy.3mf").read_bytes(),
                         b"somebody's")

    def test_a_printer_without_presets_is_refused(self):
        with self.assertRaises(ProjectError) as ctx:
            newjob.create_from_presets(
                self.exe, "My Custom Printer 0.4 nozzle", [self.stl],
                self.sandbox / "x.3mf")
        self.assertIn("no print profile or no filament", str(ctx.exception))

    def test_a_resting_object_is_left_alone(self):
        import edit_bambu_3mf as engine
        entries = engine.load_entries(support.ORCA_PROJECT)
        model = entries[engine.MODEL_ENTRY].decode("utf-8")
        self.assertEqual(newjob.set_objects_down(model, entries), model)


class MarkObjectsTests(unittest.TestCase):

    def test_every_object_is_marked_and_parts_keep_their_names(self):
        sandbox = support.make_sandbox()
        self.addCleanup(shutil.rmtree, sandbox, ignore_errors=True)
        project = support.copy_test_project(sandbox)
        support.add_duplicate_object(project)
        self.assertEqual(newjob.mark_objects(project), 2)
        objects = ProjectSession(project).objects()
        self.assertEqual(sorted(o["name"] for o in objects),
                         sorted(newjob.DONOR_MARKER + o["id"]
                                for o in objects))
        import edit_bambu_3mf as engine
        ms = engine.load_entries(project)[
            engine.MODEL_SETTINGS_ENTRY].decode("utf-8")
        self.assertIn('<metadata key="name" value="blind-Benchy.stl"/>',
                      ms, "part names are left alone")


@unittest.skipUnless(support.real_orca_exe(),
                     "OrcaSlicer not installed")
class RealNewJobIntegrationTests(unittest.TestCase):
    """Donor + real STL -> real merge -> the created project SLICES.

    This pins the whole new-job contract against the real engine: the
    merge flags, object names surviving the merge (the removal relies
    on them), and - the part upstream breaks for H2-series - that the
    resulting project is actually sliceable (rc 0, not -66)."""

    def test_created_h2c_project_slices_for_real(self):
        sandbox = support.make_sandbox()
        self.addCleanup(shutil.rmtree, sandbox, ignore_errors=True)
        donor = support.copy_test_project(sandbox, name="donor.3mf")
        # A real STL, extracted from the committed project's own mesh.
        source = ProjectSession(donor)
        shape = source.object_shape(source.objects()[0]["id"])
        self.assertIsNotNone(shape)
        stl = support.write_stl(*shape, sandbox / "extracted-model.stl")

        target = sandbox / "from-model.3mf"
        notes = newjob.create_project(support.real_orca_exe(), donor,
                                      [stl], target)
        self.assertTrue(target.is_file(), notes)
        session = ProjectSession(target)
        self.assertEqual([o["name"] for o in session.objects()],
                         ["extracted-model.stl"])

        job = orca_engine.SliceJob(support.real_orca_exe(), target)
        job.wait(600)
        self.assertEqual(job.status, "done",
                         msg=f"report: {job.report}")
        self.assertGreater(job.report["total_grams"], 10)
