"""Tests for orca_engine - slicing with OrcaSlicer's own engine.

The fake engine (tests/support.py) mimics the command line's contract:
the exit code says success or failure, the printable file appears only
on success, and the reason for a failure is in result.json or on the
last line printed.

One class runs the REAL OrcaSlicer when it is installed (skipped
otherwise) - it pins the contract the fakes are built on, so an update
that changes the command line is caught by a test, not a user.
"""

import shutil
import struct
import sys
import time
import unittest
import zipfile

import support
import newjob
import orca_engine
import webui
from slicer_project import ProjectSession


def patched_command(script, behaviour):
    """A build_command stand-in that runs the fake engine instead."""
    def build(exe, project_path, plate, out_name):
        return [sys.executable, str(script), out_name, behaviour]
    return build


class DriverTests(unittest.TestCase):

    def setUp(self):
        self.sandbox = support.make_sandbox()
        self.project = support.copy_test_project(self.sandbox)
        self.script = support.make_fake_orca_engine(self.sandbox)
        self._orig_build = orca_engine.build_command
        self._orig_timeout = orca_engine.TIMEOUT_S

    def tearDown(self):
        orca_engine.build_command = self._orig_build
        orca_engine.TIMEOUT_S = self._orig_timeout
        shutil.rmtree(self.sandbox, ignore_errors=True)

    def _job(self, behaviour, **kw):
        orca_engine.build_command = patched_command(self.script,
                                                      behaviour)
        return orca_engine.SliceJob("fake.exe", self.project, **kw)

    def test_success_run(self):
        job = self._job("success")
        job.wait(30)
        self.assertEqual(job.status, "done")
        r = job.report
        self.assertTrue(r["ok"])
        self.assertAlmostEqual(r["total_grams"], 132.52, places=2)
        self.assertAlmostEqual(r["total_time_s"], 10111, places=1)
        out = job.output_file()
        self.assertTrue(out and out.is_file())
        self.assertEqual(out.parent.parent.name, "sliced")
        self.assertTrue((job.out_dir / orca_engine.CLI_LOG_NAME)
                        .is_file())

    def test_a_one_plate_copy_is_what_the_engine_gets(self):
        # A single plate of a multi-plate project is sliced from a
        # temporary one-plate copy (as its plate 1); the output is still
        # filed after the project, and the copy's folder is cleaned up.
        seen = {}

        def build(exe, project_path, plate, out_name):
            seen["path"], seen["plate"] = project_path, plate
            return [sys.executable, str(self.script), out_name, "success"]
        orca_engine.build_command = build
        folder = self.sandbox / "one-plate"
        folder.mkdir()
        copy = folder / self.project.name
        shutil.copy2(self.project, copy)
        job = orca_engine.SliceJob("fake.exe", self.project, plate=3,
                                     engine_input=copy, engine_plate=1)
        job.wait(30)
        self.assertEqual(job.status, "done")
        self.assertEqual((str(seen["path"]), seen["plate"]),
                         (str(copy), 1))
        self.assertEqual(job.plate, 3, "the user's plate number stays")
        self.assertEqual(job.out_dir.parent,
                         self.project.parent / "sliced")
        self.assertFalse(folder.exists(), "the temporary copy is gone")
        self.assertTrue(self.project.is_file(), "the project stays")

    def test_the_engines_warnings_are_in_the_report(self):
        job = self._job("warn", plate=3, engine_plate=1)
        job.wait(30)
        self.assertEqual(job.status, "done")
        self.assertEqual(job.report["warnings"], [
            "The bed is <too> warm.",
            "Plate 3: It seems object tee.stl has a floating cantilever."])
        html = webui.render_slice_report(ProjectSession(self.project), job)
        self.assertIn(", with 2 warnings.</p>", html)
        self.assertIn('<h2 id="warnings">Warnings from OrcaSlicer</h2>', html)
        self.assertIn("<li>The bed is &lt;too&gt; warm.</li>", html)

    def test_no_warnings_no_heading(self):
        job = self._job("success")
        job.wait(30)
        self.assertEqual(job.report["warnings"], [])
        self.assertNotIn("arnings", webui.render_slice_report(
            ProjectSession(self.project), job).partition("<main")[2])

    def test_every_way_orcaslicer_writes_a_warning(self):
        log, cli = self.sandbox / "log.txt", self.sandbox / "cli.txt"
        log.write_text(
            "got warnings: a.stl is too close to others, and collisions may "
            "be caused.\nb.stl is too close to others, and collisions may be "
            "caused.\nno filament colors found in projects\n"
            "got warnings: Same.\ngot warnings: Same.\n"
            "plate 2: found slicing warnings: The object has empty layers.\n"
            "Object: c.stl, no_check=0\n", encoding="utf-8")
        cli.write_text('warning: p.3mf: value "x" for seam_position is not '
                       'valid, using "aligned" instead\n', encoding="utf-8")
        self.assertEqual(orca_engine.engine_warnings(log, cli), [
            'The value "x" of the setting seam_position is not valid. '
            'OrcaSlicer used "aligned" instead.',
            "a.stl is too close to others, and collisions may be caused.",
            "b.stl is too close to others, and collisions may be caused.",
            "Same.",
            "Plate 2: The object has empty layers. Object: c.stl"])
        self.assertEqual(orca_engine.engine_warnings(
            self.sandbox / "none", self.sandbox / "none"), [])

    def test_failure_quotes_the_engines_own_message(self):
        job = self._job("fail")
        job.wait(30)
        self.assertEqual(job.status, "failed")
        self.assertFalse(job.report["ok"])
        self.assertEqual(job.report["return_code"], 127)
        self.assertIn("Nothing to be sliced", job.report["error_string"])
        self.assertIsNone(job.output_file())

    def test_the_reason_in_result_json_is_preferred(self):
        job = self._job("refuse")
        job.wait(30)
        self.assertEqual(job.status, "failed")
        self.assertEqual(job.report["error_string"],
                         "Unsupported 3MF version.")

    def test_the_setting_named_in_the_log_joins_the_reason(self):
        log = self.sandbox / "log.txt"
        result = self.sandbox / "result.json"
        log.write_text("orca-slicer --slice 0\n\nLayer height cannot exceed "
                       "nozzle diameter.\nrun found error, return -51, "
                       "exit...\n", encoding="utf-8")
        result.write_text('{"return_code": -51, "error_string": "There are '
                          'some incorrect slicing parameters."}',
                          encoding="utf-8")
        self.assertEqual(
            orca_engine.failure_reason(result, log, 205),
            "There are some incorrect slicing parameters. Layer height "
            "cannot exceed nozzle diameter.")

    def test_on_windows_the_exit_code_gives_the_reason(self):
        # OrcaSlicer 2.5.4 writes result.json on Linux only. This is
        # what it printed on a Windows without a graphics driver.
        log = self.sandbox / "log.txt"
        no_result = self.sandbox / "result.json"
        log.write_text("orca-slicer.exe --slice 0\n\n"
                       "Loading MESA OpenGL library: C:\\mesa\\opengl32.dll\n"
                       "MESA OpenGL library was not loaded\n"
                       "Slic3r::CLI::run found error, exit\n",
                       encoding="utf-8")
        reason = orca_engine.failure_reason(no_result, log, 2 ** 32 - 24)
        self.assertTrue(reason.startswith("Unsupported 3MF version."),
                        reason)
        self.assertNotIn("MESA", reason)
        # A crash (access violation) has no reason of OrcaSlicer's.
        self.assertIn("without an error message", orca_engine.failure_reason(
            no_result, log, 0xC0000005))

    def test_other_exit_codes_are_not_read_as_reasons(self):
        # Killed by a signal on Linux; cut to one byte; not given.
        for rc in (-11, 232, 0, 1, None, 2 ** 32 - 1):
            self.assertEqual(orca_engine.exit_reason(rc), "", rc)

    def test_a_crash_without_words_is_a_failure(self):
        job = self._job("crash")
        job.wait(30)
        self.assertEqual(job.status, "failed")
        self.assertIn("without an error message",
                      job.report["error_string"])

    def test_cancel_kills_the_engine(self):
        job = self._job("hang")
        time.sleep(0.5)
        job.cancel()
        job.wait(30)
        self.assertEqual(job.status, "cancelled")
        self.assertIn("cancelled", job.describe().lower())

    def test_timeout_gives_up_honestly(self):
        orca_engine.TIMEOUT_S = 2
        job = self._job("hang")
        job.wait(60)
        self.assertEqual(job.status, "timeout")
        self.assertIn("stopped", job.report["problem"])

    def test_unrunnable_engine_is_a_friendly_failure(self):
        # Unpatched build_command with an "exe" that is a plain text
        # file: Windows refuses to run it, and the driver must answer
        # in words, never with a traceback.
        fake_exe = self.sandbox / "not-an-engine.exe"
        fake_exe.write_bytes(b"")
        job = orca_engine.SliceJob(fake_exe, self.project)
        job.wait(30)
        self.assertEqual(job.status, "failed")
        self.assertIn("could not be started", job.report["problem"])

    def test_on_finish_callback_fires(self):
        seen = []
        orca_engine.build_command = patched_command(self.script,
                                                      "success")
        job = orca_engine.SliceJob("fake.exe", self.project,
                                     on_finish=seen.append)
        job.wait(30)
        self.assertEqual(seen, [job])

    def test_prune_keeps_only_the_newest_runs(self):
        sliced = self.project.parent / "sliced"
        for day in range(10, 23):
            (sliced / f"2026-08-{day} run").mkdir(parents=True)
        orca_engine.prune_runs(self.project, keep=10)
        left = sorted(d.name for d in sliced.iterdir())
        self.assertEqual(len(left), 10)
        self.assertNotIn("2026-08-10 run", left)
        self.assertIn("2026-08-22 run", left)


class FriendlyDurationTests(unittest.TestCase):

    def test_words_never_clock_faces(self):
        fd = orca_engine.friendly_duration
        self.assertEqual(fd(1), "1 second")
        self.assertEqual(fd(45), "45 seconds")
        self.assertEqual(fd(90), "2 minutes")
        self.assertEqual(fd(3600), "1 hour")
        self.assertEqual(fd(10502), "2 hours 55 minutes")


@unittest.skipUnless(support.real_orca_exe(),
                     "OrcaSlicer not installed")
class RealEngineIntegrationTests(unittest.TestCase):
    """Slices the committed blind-Benchy project with the REAL CLI
    (about a minute). This is the contract pin: if an OrcaSlicer update
    changes the CLI's flags or the output file, this fails first."""

    def test_slices_the_committed_benchy_project(self):
        sandbox = support.make_sandbox()
        self.addCleanup(shutil.rmtree, sandbox, ignore_errors=True)
        project = sandbox / "benchy.3mf"
        shutil.copy2(support.ORCA_PROJECT, project)
        job = orca_engine.SliceJob(support.real_orca_exe(), project)
        job.wait(600)
        self.assertEqual(job.status, "done",
                         msg=f"report: {job.report}")
        r = job.report
        self.assertGreater(r["total_grams"], 20)
        self.assertGreater(r["total_time_s"], 1000)
        out = job.output_file()
        self.assertTrue(out and out.stat().st_size > 100000)

    def test_solid_infill_is_the_same_with_every_pattern(self):
        """At 100% OrcaSlicer fills everything solid and does not use the
        infill pattern, so no pattern is wrong there (all 26 of 2.5.4
        compared on 2026-12-29)."""
        sandbox = support.make_sandbox()
        self.addCleanup(shutil.rmtree, sandbox, ignore_errors=True)
        exe = support.real_orca_exe()
        model = sandbox / "block.stl"
        corner = [(x, y, z) for x in (0, 20) for y in (0, 20) for z in (0, 3)]
        faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6),
                 (0, 2, 6, 4), (1, 5, 7, 3)]
        triangles = [t for a, b, c, d in faces for t in ((a, b, c), (a, c, d))]
        model.write_bytes(bytes(80) + struct.pack("<I", 12) + b"".join(
            struct.pack("<12fH", 0, 0, 0, *corner[a], *corner[b], *corner[c],
                        0) for a, b, c in triangles))
        project = sandbox / "block.3mf"
        newjob.create_from_presets(exe, "Bambu Lab A1 mini 0.4 nozzle",
                                   [model], project)
        moves = {}
        for density in ("100%", "50%"):
            for pattern in ("grid", "gyroid"):
                session = ProjectSession(project)
                session.stage_setting("sparse_infill_density", density)
                session.stage_setting("sparse_infill_pattern", pattern)
                session.save()
                job = orca_engine.SliceJob(exe, project)
                job.wait(600)
                self.assertEqual(job.status, "done", msg=str(job.report))
                with zipfile.ZipFile(job.output_file()) as z:
                    gcode = z.read("Metadata/plate_1.gcode").decode("utf-8")
                moves[density, pattern] = [
                    line.partition(";")[0] for line in gcode.splitlines()
                    if line.startswith(("G0 ", "G1 ", "G2 ", "G3 "))]
        self.assertGreater(len(moves["100%", "grid"]), 100)
        self.assertTrue(moves["100%", "grid"] == moves["100%", "gyroid"])
        self.assertFalse(moves["50%", "grid"] == moves["50%", "gyroid"])

    def test_the_real_warnings_are_found(self):
        """A plate on a post needs supports, which OrcaSlicer says while
        slicing; precise walls need another wall order, which it says
        before. On Windows too, where it writes no result.json."""
        sandbox = support.make_sandbox()
        self.addCleanup(shutil.rmtree, sandbox, ignore_errors=True)
        exe = support.real_orca_exe()
        faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6),
                 (0, 2, 6, 4), (1, 5, 7, 3)]
        triangles = []
        for low, high in (((15, 15, 0), (25, 25, 15)),
                          ((0, 0, 15), (40, 40, 20))):
            corner = [(x, y, z) for x in (low[0], high[0])
                      for y in (low[1], high[1]) for z in (low[2], high[2])]
            for a, b, c, d in faces:
                triangles += [(corner[a], corner[b], corner[c]),
                              (corner[a], corner[c], corner[d])]
        model = sandbox / "table.stl"
        model.write_bytes(
            bytes(80) + struct.pack("<I", len(triangles)) + b"".join(
                struct.pack("<12fH", 0, 0, 0, *a, *b, *c, 0)
                for a, b, c in triangles))
        project = sandbox / "table.3mf"
        newjob.create_from_presets(exe, "Bambu Lab A1 mini 0.4 nozzle",
                                   [model], project)
        session = ProjectSession(project)
        session.stage_setting("enable_support", "0")
        session.stage_setting("precise_outer_wall", "1")
        session.stage_setting("wall_sequence", "outer wall/inner wall")
        session.save()
        job = orca_engine.SliceJob(exe, project)
        job.wait(600)
        self.assertEqual(job.status, "done", msg=str(job.report))
        said = "\n".join(job.report["warnings"])
        self.assertIn("Plate 1: It seems object table.stl has", said)
        self.assertIn("The precise wall option will be ignored", said)

    def test_a_project_of_a_newer_bambu_studio_is_refused_in_words(self):
        sandbox = support.make_sandbox()
        self.addCleanup(shutil.rmtree, sandbox, ignore_errors=True)
        project = support.copy_test_project(sandbox)
        job = orca_engine.SliceJob(support.real_orca_exe(), project)
        job.wait(600)
        self.assertEqual(job.status, "failed")
        self.assertIn("Unsupported 3MF version", job.report["error_string"])
