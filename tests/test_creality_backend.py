"""The Creality Print backend: format read, engine driver, presets.

Built on the real-machine probes of 2026-09-01 (docs\\log.md); the
committed specimen is Edis's own Dodecagon plant cover, saved from
Creality Print 7.2.2.
"""

import shutil
import sys
import time
import unittest
import zipfile

import support

import backends
import creality_compat
import creality_engine
import toolpath

SPECIMEN = (support.REPO_ROOT / "testdata"
            / "dodecagon-plant-cover-saved-from-creality-print.3mf")


class TestBackendSurface(unittest.TestCase):
    def setUp(self):
        self.backend = backends.get_backend("creality")

    def test_identity_and_parts(self):
        self.assertEqual(self.backend.display_name, "Creality Print")
        self.assertTrue(self.backend.supported)
        self.assertIsNone(self.backend.newjob)
        self.assertIs(self.backend.engine, creality_engine)
        self.assertIn("import", self.backend.texts.SHORTCUTS)

    def test_opens_the_committed_specimen(self):
        sandbox = support.make_sandbox()
        self.addCleanup(shutil.rmtree, sandbox, ignore_errors=True)
        project = sandbox / "dodecagon.3mf"
        shutil.copy2(SPECIMEN, project)
        session = self.backend.open_project(project)
        self.assertEqual(len(session.objects()), 1)
        self.assertIn("Creality K2 Plus 0.4 nozzle",
                      " ".join(session.summary()))
        # 7.2 is the verified series - no version caution, and an
        # absent changed-settings list is normal (nothing changed).
        self.assertEqual(session.structure_notes, [])

    def test_preset_lists_filter_by_model(self):
        sandbox = support.make_sandbox()
        self.addCleanup(shutil.rmtree, sandbox, ignore_errors=True)
        exe = support.make_fake_creality(sandbox)
        lists = self.backend.preset_lists(
            exe, "Creality K2 Plus 0.4 nozzle")
        self.assertIn("0.20mm Standard @Creality K2 Plus 0.4 nozzle",
                      lists["process"])
        self.assertNotIn(
            "0.20mm Standard @Creality Ender-3 V3 0.4 nozzle",
            lists["process"])
        self.assertIn("Hyper PLA @Creality K2 Plus 0.4 nozzle",
                      lists["filament"])
        self.assertIn("Creality Ender-3 V3 0.4 nozzle",
                      lists["machine"])

    def test_session_scope_of_uses_creality_library(self):
        sandbox = support.make_sandbox()
        self.addCleanup(shutil.rmtree, sandbox, ignore_errors=True)
        exe = support.make_fake_creality(sandbox)
        project = sandbox / "dodecagon.3mf"
        shutil.copy2(SPECIMEN, project)
        session = self.backend.open_project(project, slicer_exe=exe)
        self.assertEqual(session.scope_of("nozzle_temperature"),
                         "filament")
        self.assertEqual(session.scope_of("wall_loops"), "process")


class TestPerSlicerShortLists(unittest.TestCase):
    """Edis's 2026-09-01 finding: with Creality active, the Start
    page offered only Bambu printers. The learned short lists are
    per-slicer now; the old plain-list config format reads as
    Bambu's."""

    def setUp(self):
        import server
        self.server = server

    def test_old_list_format_belongs_to_bambu(self):
        config = {"slicer": "bambu",
                  "known_printers": ["Bambu Lab H2C 0.4 nozzle"]}
        self.assertEqual(self.server.known(config, "known_printers"),
                         ["Bambu Lab H2C 0.4 nozzle"])
        config["slicer"] = "creality"
        self.assertEqual(self.server.known(config, "known_printers"),
                         [])

    def test_learning_stays_with_the_active_slicer(self):
        config = {"slicer": "creality",
                  "known_printers": ["Bambu Lab H2C 0.4 nozzle"]}
        self.server.learn(config, "known_printers",
                          ["Creality K2 Plus 0.4 nozzle"])
        self.assertEqual(self.server.known(config, "known_printers"),
                         ["Creality K2 Plus 0.4 nozzle"])
        config["slicer"] = "bambu"
        self.assertEqual(self.server.known(config, "known_printers"),
                         ["Bambu Lab H2C 0.4 nozzle"])


class TestStartAndHomeFindings(unittest.TestCase):
    """Edis's 2026-09-01 findings, minutes after the first: an empty
    printer short list rendered NOTHING instead of explaining itself,
    and the home page never said which slicer is active."""

    def test_empty_printer_list_explains_itself(self):
        import webui
        html = webui.render_start("Creality Print", [])
        self.assertIn("Which printer is this job for?", html)
        self.assertIn("No printers are on your Creality Print short "
                      "list yet", html)

    def test_home_names_the_active_slicer(self):
        import webui
        html = webui.render_home({}, [], slicer_name="Creality Print")
        self.assertIn("Active slicer", html)
        self.assertIn("Creality Print", html)

class TestPathNormalizing(unittest.TestCase):
    """Edis's 2026-09-01 finding: pasting the desktop shortcut
    ("Creality Print 7.1.lnk") as the slicer path gave WinError 193
    at launch. Paths are the app's job to format."""

    def test_shortcut_resolves_to_its_target(self):
        import config_store
        path, note = config_store.normalize_exe_path(
            r'"C:\Users\Public\Desktop\Creality Print 7.1.lnk"',
            resolver=lambda p: r"C:\Real\CrealityPrint.exe")
        self.assertEqual(path, r"C:\Real\CrealityPrint.exe")
        self.assertIn("shortcut", note)

    def test_unresolvable_shortcut_says_so(self):
        import config_store
        path, note = config_store.normalize_exe_path(
            r"C:\gone.lnk", resolver=lambda p: None)
        self.assertEqual(path, r"C:\gone.lnk")
        self.assertIn("could not be resolved", note)

    def test_quotes_and_spaces_are_stripped(self):
        import config_store
        path, note = config_store.normalize_exe_path(
            '  "C:\\Program Files\\X\\x.exe"  ')
        self.assertEqual(path, "C:\\Program Files\\X\\x.exe")
        self.assertEqual(note, "")

    def test_backends_name_their_programs(self):
        self.assertIn("CrealityPrint.exe",
                      backends.get_backend("creality").exe_names)
        self.assertIn("bambu-studio.exe",
                      backends.get_backend("bambu").exe_names)


class TestCompat(unittest.TestCase):
    def test_series_parses_the_application_string(self):
        self.assertEqual(
            creality_compat.series("Creality_Print V7.2.2.5483 Release"),
            "7.2")
        self.assertEqual(creality_compat.series("7.2.2.5483"), "7.2")
        self.assertEqual(creality_compat.series("BambuStudio-02.08"), "")

    def test_verified_series_stays_quiet(self):
        self.assertIsNone(creality_compat.unverified_note(
            "Creality_Print V7.2.2.5483 Release", "This project"))

    def test_unverified_series_gets_a_caution(self):
        note = creality_compat.unverified_note(
            "Creality_Print V8.0.1.100 Release", "This project")
        self.assertIn("8.0", note)
        self.assertIn("not been verified", note)


class TestEngine(unittest.TestCase):
    def setUp(self):
        self.sandbox = support.make_sandbox()
        self.addCleanup(shutil.rmtree, self.sandbox,
                        ignore_errors=True)
        self.project = self.sandbox / "dodecagon.3mf"
        shutil.copy2(SPECIMEN, self.project)
        self.script = support.make_fake_orca_engine(self.sandbox)
        self._original = creality_engine.build_command

    def tearDown(self):
        creality_engine.build_command = self._original

    def _patch(self, behaviour):
        script = self.script
        creality_engine.build_command = \
            lambda exe, project, plate, out: \
            [sys.executable, str(script), out, behaviour]

    def test_success_report_from_slice_info(self):
        self._patch("success")
        job = creality_engine.SliceJob("exe", self.project)
        job.wait(30)
        self.assertEqual(job.status, "done")
        r = job.report
        self.assertTrue(r["ok"])
        self.assertEqual(r["total_time_s"], 10111.0)
        self.assertAlmostEqual(r["total_grams"], 132.52)
        self.assertEqual(r["plates"][0]["filaments"][0]["slot"], 1)
        self.assertEqual(r["plates"][0]["features"], [])
        self.assertEqual(r["warnings"], [])
        self.assertTrue(job.output_file())

    def test_failure_quotes_the_stdout_reason(self):
        self._patch("fail")
        job = creality_engine.SliceJob("exe", self.project)
        job.wait(30)
        self.assertEqual(job.status, "failed")
        self.assertIn("Nothing to be sliced",
                      job.report["error_string"])
        self.assertEqual(job.report["return_code"], 127)
        self.assertIsNone(job.output_file())

    def test_crash_reports_honestly(self):
        self._patch("crash")
        job = creality_engine.SliceJob("exe", self.project)
        job.wait(30)
        self.assertEqual(job.status, "failed")
        self.assertIn("without an error message",
                      job.report["error_string"])

    def test_cancel_still_works_through_the_subclass(self):
        self._patch("hang")
        job = creality_engine.SliceJob("exe", self.project)
        time.sleep(0.5)
        job.cancel()
        job.wait(30)
        self.assertEqual(job.status, "cancelled")


class TestCreality73Engine(unittest.TestCase):
    """Creality Print 7.3.3 (2026-12-01) dropped --export-3mf; it
    slices headless only with --cli and writes plain plate_N.gcode.
    Orca-Accessible-Wrapper packs that into the .gcode.3mf the rest reads."""

    EXE = r"C:\Program Files\Creality\Creality Print 7.0\CrealityPrint.exe"

    def setUp(self):
        self.sandbox = support.make_sandbox()
        self.addCleanup(shutil.rmtree, self.sandbox, ignore_errors=True)
        self.project = self.sandbox / "dodecagon.3mf"
        shutil.copy2(SPECIMEN, self.project)
        self.cli = support.make_fake_creality_cli_engine(self.sandbox)
        self.old = support.make_fake_orca_engine(self.sandbox)
        self.addCleanup(setattr, creality_engine, "build_command",
                        creality_engine.build_command)
        self.addCleanup(setattr, creality_engine, "build_cli_command",
                        creality_engine.build_cli_command)

    def _patch(self, cli_behaviour, old_behaviour="success"):
        cli, old = self.cli, self.old
        creality_engine.build_cli_command =             lambda exe, project, plate, out_dir:             [sys.executable, str(cli), str(out_dir), cli_behaviour]
        creality_engine.build_command =             lambda exe, project, plate, out:             [sys.executable, str(old), out, old_behaviour]

    def test_the_real_command_shape(self):
        cmd = creality_engine.build_cli_command(
            self.EXE, "p.3mf", 2, "C:\run\plates")
        self.assertEqual(cmd[1:], ["--cli", "--slice", "2", "--outputdir",
                                   "C:\run\plates", "--need-gcode-file",
                                   "p.3mf"])

    def test_only_creality_print_gets_the_new_form(self):
        self.assertTrue(creality_engine.uses_cli_form(self.EXE))
        self.assertFalse(creality_engine.uses_cli_form(
            r"C:\Program Files\OrcaSlicer\orca-slicer.exe"))
        self.assertFalse(creality_engine.uses_cli_form(
            r"C:\Program Files\AnycubicSlicerNext\AnycubicSlicerNext.exe"))

    def test_plain_gcode_becomes_the_usual_sliced_file(self):
        self._patch("ok")
        job = creality_engine.SliceJob(self.EXE, self.project)
        job.wait(30)
        self.assertEqual(job.status, "done", job.report)
        self.assertTrue(job.cli_form)
        r = job.report
        self.assertEqual(r["total_time_s"], 9962.0)
        self.assertAlmostEqual(r["total_grams"], 136.82)
        self.assertEqual([f["slot"] for f in r["plates"][0]["filaments"]],
                         [1, 2])
        self.assertEqual([o["name"] for o in r["plates"][0]["objects"]],
                         ["Dodecagon_plant_cover.stl"])
        out = job.output_file()
        with zipfile.ZipFile(out) as z:
            names = z.namelist()
            self.assertIn("Metadata/plate_1.gcode", names)
            self.assertIn("3D/3dmodel.model", names)
        self.assertIn("G28", toolpath.gcode_text(out, "1"))
        self.assertFalse((job.out_dir / creality_engine.PLATES_DIR).exists())

    def test_an_older_creality_print_is_asked_the_old_way(self):
        self._patch("refused", "success")
        job = creality_engine.SliceJob(self.EXE, self.project)
        job.wait(30)
        self.assertEqual(job.status, "done", job.report)
        self.assertFalse(job.cli_form)
        self.assertEqual(job.report["total_time_s"], 10111.0)

    def test_a_refusal_is_told_in_the_engines_words(self):
        self._patch("fail")
        job = creality_engine.SliceJob(self.EXE, self.project)
        job.wait(30)
        self.assertEqual(job.status, "failed")
        self.assertIn("Nothing to be sliced", job.report["error_string"])

    def test_success_without_gcode_fails_honestly(self):
        self._patch("silent")
        job = creality_engine.SliceJob(self.EXE, self.project)
        job.wait(30)
        self.assertEqual(job.status, "failed")
        self.assertIn("could not be collected", job.report["error_string"])

    def test_durations_in_words(self):
        self.assertEqual(creality_engine.parse_duration("2h 46m 2s"), 9962)
        self.assertEqual(creality_engine.parse_duration("1d 1m"), 86460)
        self.assertEqual(creality_engine.parse_duration("soon"), 0)


if __name__ == "__main__":
    unittest.main()
