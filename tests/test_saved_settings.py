"""Settings saved under a name, and new projects that start from them."""

import json
import shutil
import sys
import unittest
from unittest import mock

import support
import config_store
import newjob
import orca_engine
import saved_settings
import server
from errors import ProjectError
from slicer_project import ProjectSession
from test_printers import Case, H2C, X1C

MATTE = "Bambu PLA Matte @BBL H2C"


class SavedCase(Case):

    def setUp(self):
        super().setUp()
        self.projects.mkdir()
        self.configured(printers=[H2C, X1C])
        self.session = self.open(support.copy_test_project(self.projects))

    def open(self, path):
        session = ProjectSession(path, slicer_exe=str(self.exe))
        # Names that the stand-in library has.
        session.settings["print_settings_id"] = "0.20mm Standard @BBL H2C"
        session.settings["filament_settings_id"] = [
            MATTE] * session.filament_count()
        session.settings.pop("different_settings_to_system", None)
        server.state["session"] = session
        self.addCleanup(server.state.update, session=None)
        return session


class SaveTests(SavedCase):

    def test_only_what_differs_is_kept_staged_changes_too(self):
        self.session.stage_setting("wall_loops", "7")
        entry = saved_settings.save(self.session, "  Strong   parts ")
        self.assertEqual(entry["name"], "Strong parts")
        self.assertEqual(entry["printer"], H2C)
        self.assertEqual(entry["process"], "0.20mm Standard @BBL H2C")
        self.assertEqual(set(entry["filaments"]), {MATTE})
        self.assertEqual(entry["changes"], {"wall_loops": "7"})
        self.assertEqual(saved_settings.load(), [entry])
        # The project is as it was.
        self.assertEqual(len(self.session.pending), 1)
        self.assertNotEqual(self.session.settings["wall_loops"], "7")

    def test_a_staged_profile_replaces_the_changes_made_on_the_old_one(self):
        self.session.stage_setting("wall_loops", "7")
        self.session.stage_preset("process", "Test Strength @BBL H2C")
        entry = saved_settings.capture(self.session)
        self.assertEqual(entry["process"], "Test Strength @BBL H2C")
        self.assertNotIn("wall_loops", entry["changes"])

    def test_the_build_plate_is_kept(self):
        value = self.session.bed_type_choices()[-1][0]
        self.session.stage_bed_type(value)
        entry = saved_settings.capture(self.session)
        self.assertEqual(entry["bed_type"], value)
        self.assertNotIn("curr_bed_type", entry["changes"])

    def test_object_settings_are_left_out(self):
        oid = self.session.objects()[0]["id"]
        self.session.stage_object_setting(oid, "wall_loops", "9")
        self.assertEqual(saved_settings.capture(self.session)["changes"], {})

    def test_a_taken_name_is_replaced_only_when_asked(self):
        first = saved_settings.save(self.session, "Strong")
        self.session.stage_setting("wall_loops", "7")
        with self.assertRaises(ProjectError):
            saved_settings.save(self.session, "strong")
        self.assertEqual(saved_settings.load(), [first])
        second = saved_settings.save(self.session, "strong", replace=True)
        self.assertEqual(second["id"], first["id"])
        self.assertEqual(saved_settings.load(), [second])

    def test_an_unknown_profile_is_refused(self):
        self.session.settings["print_settings_id"] = "Not here"
        with self.assertRaises(ProjectError) as ctx:
            saved_settings.save(self.session, "x")
        self.assertIn("Not here", str(ctx.exception))
        self.assertEqual(saved_settings.load(), [])

    def test_a_damaged_file_is_never_overwritten(self):
        path = self.sandbox / "saved-settings.json"
        for text in ("{", "[]", '{"saved": [{"name": "x"}]}'):
            path.write_text(text)
            with self.assertRaises(ProjectError):
                saved_settings.save(self.session, "x")
            self.assertEqual(path.read_text(), text)


class PageTests(SavedCase):

    def test_the_presets_tab_leads_to_the_page(self):
        _w, body = self.get("/project/presets")
        self.assertIn('href="/project/save-settings"', body)

    def test_the_page_names_what_is_kept_and_what_is_not(self):
        obj = self.session.objects()[0]
        self.session.stage_setting("wall_loops", "7")
        self.session.stage_object_setting(obj["id"], "enable_support", "1")
        _w, body = self.get("/project/save-settings")
        label = self.session.catalog.label_for
        self.assertIn('<label for="settings-name">', body)
        self.assertIn(f"<li>{label('wall_loops')}: 7</li>", body)
        self.assertIn(f"<li>{obj['name']}: {label('enable_support')}</li>",
                      body)
        self.assertLess(body.index("What is not kept"),
                        body.index('id="btn-save-settings"'))

    def test_without_object_settings_nothing_is_said_about_them(self):
        _w, body = self.get("/project/save-settings")
        self.assertNotIn("What is not kept", body)

    def test_saving_then_replacing(self):
        where, _b = self.request("POST", "/project/save-settings",
                                 name="Strong")
        self.assertIn("Saved the settings as Strong", where)
        self.session.stage_setting("wall_loops", "7")
        where, _b = self.request("POST", "/project/save-settings",
                                 name="strong")
        self.assertIn("Not saved: You already have", where)
        _w, body = self.get("/project/save-settings?name=strong")
        self.assertIn("Replace the saved settings", body)
        # Another name typed on that page never replaces a third one.
        saved_settings.save(self.session, "Other")
        where, _b = self.request("POST", "/project/save-settings",
                                 name="Other", replace="Strong")
        self.assertIn("Not saved: You already have", where)
        where, _b = self.request("POST", "/project/save-settings",
                                 name="Strong", replace="Strong")
        self.assertIn("Saved the settings as Strong", where)
        self.assertEqual(saved_settings.find(H2C, "Strong")["changes"],
                         {"wall_loops": "7"})

    def test_an_empty_name_is_asked_for(self):
        where, _b = self.request("POST", "/project/save-settings", name=" ")
        self.assertIn("Type a name", where)
        self.assertEqual(saved_settings.load(), [])


class StartTests(SavedCase):

    def new_job(self, printer):
        script = support.make_fake_export(self.sandbox)
        model = self.sandbox / "part.stl"
        model.write_bytes(b"\0" * 84)
        self.filaments = None

        def command(exe, machine, process, filaments, models, out):
            self.process = json.loads(process.read_text(encoding="utf-8"))
            self.filaments = [json.loads(f.read_text(encoding="utf-8"))
                              for f in filaments]
            return [sys.executable, str(script), out,
                    str(support.TEST_PROJECT)]
        with mock.patch.object(newjob, "build_from_presets_command", command):
            where, _b = self.request("POST", "/new-job", project_name="part",
                                     printer=printer, model_path=str(model))
            if where != "/building":
                return where
            server.state["build_job"].wait(60)
        return self.get("/building")[0]

    def test_the_defaults_come_first_and_say_what_they_give(self):
        entry = saved_settings.save(self.session, "Strong")
        _w, body = self.get("/start")
        default = body.index(f"{H2C}, OrcaSlicer&#x27;s defaults")
        own = body.index(f"{H2C}, your saved settings Strong")
        self.assertLess(default, own)
        self.assertLess(own, body.index(f"{X1C}, OrcaSlicer&#x27;s defaults"))
        self.assertIn(f'value="saved:{entry["id"]}"', body)
        self.assertIn("Bambu PLA Matte, 0.20mm Standard, build plate: "
                      "Cool plate", body)

    def test_a_new_project_gets_the_saved_settings(self):
        plate = self.session.bed_type_choices()[-1][0]
        self.session.stage_setting("wall_loops", "7")
        self.session.stage_bed_type(plate)
        entry = saved_settings.save(self.session, "Strong")
        where = self.new_job(f"saved:{entry['id']}")
        self.assertIn("with your saved settings Strong", where)
        self.assertEqual(self.process["name"], entry["process"])
        self.assertEqual([f["name"] for f in self.filaments],
                         entry["filaments"])
        made = server.state["session"]
        self.assertEqual(made.path.name, "part.3mf")
        self.assertEqual(made.settings["wall_loops"], "7")
        self.assertEqual(made.settings["curr_bed_type"], plate)
        # OrcaSlicer drops a changed value that is not registered here.
        self.assertIn("wall_loops", made.settings[
            "different_settings_to_system"][0].split(";"))
        self.assertEqual(made.pending, [])
        self.assertEqual(made.list_backups(), [])

    def test_a_problem_keeps_the_choice(self):
        entry = saved_settings.save(self.session, "Strong")
        self.configured(printers=[H2C])
        _w, body = self.get("/start")
        self.assertIn(f'value="{H2C}" checked', body)
        where, _b = self.request("POST", "/new-job", project_name="",
                                 printer=f"saved:{entry['id']}")
        _w, body = self.get(where.replace(" ", "%20"))
        self.assertIn(f'value="saved:{entry["id"]}" checked', body)

    def test_the_newest_project_is_not_copied(self):
        where = self.new_job(H2C)
        self.assertIn("OrcaSlicer's own presets", where)
        self.assertEqual(len(self.filaments), 1)

    def test_settings_that_are_gone_are_explained(self):
        self.assertIn("do not exist any more", self.new_job("saved:nothing"))

    def test_a_damaged_file_still_leaves_the_defaults(self):
        (self.sandbox / "saved-settings.json").write_text("{")
        _w, body = self.get("/start")
        self.assertIn("could not be read", body)
        self.assertIn(f'value="{H2C}"', body)


class UseTests(SavedCase):
    """Saved settings on a project that is open already."""

    def setUp(self):
        super().setUp()
        self.session.stage_setting("wall_loops", "7")
        self.entry = saved_settings.save(self.session, "Strong")
        self.session.discard_many(range(9))
        patch = mock.patch.object(newjob, "create_from_presets", self.make)
        patch.start()
        self.addCleanup(patch.stop)

    def make(self, exe, _printer, _models, target, saved=None):
        """What the engine makes of the saved settings."""
        shutil.copy2(support.TEST_PROJECT, target)
        made = ProjectSession(target, slicer_exe=exe)
        made.settings["print_settings_id"] = saved["process"]
        made.settings["filament_settings_id"] = saved["filaments"]
        made.settings.pop("different_settings_to_system", None)
        saved_settings.apply_changes(made, saved)
        made.save()

    def use(self, entry=None):
        return self.request("POST", "/project/use-settings",
                            saved=(entry or self.entry)["id"])[0]

    def test_the_presets_tab_offers_those_of_this_printer(self):
        other = dict(self.entry, id="other", name="Elsewhere", printer=X1C)
        saved_settings._store([self.entry, other])
        _w, body = self.get("/project/presets")
        self.assertIn(f'value="{self.entry["id"]}"', body)
        self.assertNotIn("Elsewhere", body)

    def test_they_replace_the_projects_settings_after_review(self):
        obj = self.session.objects()[0]
        self.session.stage_object_setting(obj["id"], "enable_support", "1")
        self.session.stage_setting("sparse_infill_density", "44%")
        before = self.session.path.read_bytes()
        where = self.use()
        self.assertTrue(where.startswith("/project/review"), where)
        self.assertEqual(self.session.effective_setting("wall_loops"), "7")
        self.assertNotEqual(self.session.effective_setting(
            "sparse_infill_density"), "44%")
        self.assertEqual(self.session.path.read_bytes(), before)
        _w, body = self.get("/project/review")
        self.assertIn("Objects that keep their own settings", body)
        self.session.save()
        self.assertEqual(self.session.settings["wall_loops"], "7")
        self.assertEqual(self.session.object_overrides(obj["id"])[
            "enable_support"], "1")
        self.assertIn("already", self.use())

    def test_a_value_the_new_preset_would_change_is_kept_and_said(self):
        self.session.stage_setting("wall_loops", "7")
        self.session.save()
        self.session.stage_preset("process", "Test Strength @BBL H2C")
        self.session.save()
        self.session.settings["wall_loops"] = "7"
        self.assertTrue(self.use().startswith("/project/review"))
        _w, body = self.get("/project/review")
        self.assertIn("stays 7; the new preset alone would make it 2", body)
        self.session.save()
        self.assertEqual(self.session.settings["wall_loops"], "7")
        self.assertIn("wall_loops", self.session.settings[
            "different_settings_to_system"][0].split(";"))

    def test_a_setting_that_goes_back_is_not_registered_any_more(self):
        self.session.stage_setting("enable_support", "1")
        self.session.save()
        self.use()
        self.session.save()
        self.assertNotIn("enable_support", self.session.settings[
            "different_settings_to_system"][0].split(";"))

    def test_other_filament_counts_and_printers_change_nothing(self):
        self.session.stage_setting("wall_loops", "4")
        more = dict(self.entry, id="more", filaments=[MATTE] * 9)
        other = dict(self.entry, id="other", printer=X1C)
        saved_settings._store([more, other])
        for entry, words in ((more, "for 9 filaments, but this project has"),
                             (other, f"for {X1C}, but this project is for")):
            where = self.use(entry)
            self.assertIn(words, where)
            self.assertIn("Nothing was changed", where)
            self.assertEqual([c["new"] for c in self.session.pending], ["4"])


class ManageTests(SavedCase):

    def setUp(self):
        super().setUp()
        self.entry = saved_settings.save(self.session, "Strong")
        self.url = f"/saved-settings/{self.entry['id']}"

    def test_the_list_leads_to_each_one(self):
        _w, body = self.get("/saved-settings")
        self.assertIn(f'<a href="{self.url}">Strong</a>', body)
        _w, body = self.get(self.url)
        self.assertIn('<label for="settings-name">New name</label>', body)
        self.assertIn("Delete Strong", body)
        for page in ("/start", "/project/presets"):
            self.assertIn('href="/saved-settings"', self.get(page)[1])

    def test_renaming(self):
        where, _b = self.request("POST", self.url, action="rename",
                                 name="Strong parts")
        self.assertIn("Renamed Strong to Strong parts", where)
        self.assertEqual(saved_settings.load(),
                         [{**self.entry, "name": "Strong parts"}])

    def test_a_taken_or_empty_name_is_refused(self):
        saved_settings.save(self.session, "Other")
        before = saved_settings.load()
        for name, words in (("other", "already have"), ("", "Type a name")):
            where, _b = self.request("POST", self.url, action="rename",
                                     name=name)
            self.assertTrue(where.startswith(self.url))
            self.assertIn(words, where)
        self.assertEqual(saved_settings.load(), before)

    def test_deleting_leaves_the_others(self):
        other = saved_settings.save(self.session, "Other")
        where, _b = self.request("POST", self.url, action="delete")
        self.assertIn("Deleted the saved settings Strong", where)
        self.assertEqual(saved_settings.load(), [other])
        self.assertIn("do not exist any more", self.get(self.url)[0])
        where, _b = self.request("POST", self.url, action="delete")
        self.assertIn("deleted already", where)


@unittest.skipUnless(support.real_orca_exe(), "OrcaSlicer not installed")
class RealEngineTests(unittest.TestCase):

    def test_several_filaments_and_changes_reach_the_sliced_project(self):
        sandbox = support.make_sandbox()
        self.addCleanup(shutil.rmtree, sandbox, ignore_errors=True)
        exe = str(support.real_orca_exe())
        printer = "Bambu Lab A1 mini 0.4 nozzle"
        corners = [(x, y, z) for z in (0, 6) for y in (0, 20)
                   for x in (0, 20)]
        faces = [(0, 2, 1), (1, 2, 3), (4, 5, 6), (5, 7, 6), (0, 1, 4),
                 (1, 5, 4), (2, 6, 3), (3, 6, 7), (0, 4, 2), (2, 4, 6),
                 (1, 3, 5), (3, 7, 5)]
        model = support.write_stl(corners, faces, sandbox / "block.stl")
        first = sandbox / "first.3mf"
        saved = {"name": "Two", "printer": printer,
                 "process": "0.20mm Standard @BBL A1M",
                 "filaments": ["Bambu PLA Basic @BBL A1M",
                               "Bambu PETG HF @BBL A1M"],
                 "bed_type": "Textured PEI Plate",
                 "changes": {"wall_loops": "5"}}
        newjob.create_from_presets(exe, printer, [model], first, saved=saved)
        session = ProjectSession(first, slicer_exe=exe)
        self.assertEqual(session.filament_names(), saved["filaments"])
        # What is saved from it makes the same project again.
        with mock.patch.object(config_store, "CONFIG_PATH",
                               sandbox / "config.json"):
            session.stage_setting("nozzle_temperature", [
                "215", *session.settings["nozzle_temperature"][1:]])
            entry = saved_settings.save(session, "Again")
        self.assertEqual(set(entry["changes"]),
                         {"wall_loops", "nozzle_temperature"})
        second = sandbox / "second.3mf"
        notes = newjob.create_from_presets(exe, printer, [model], second,
                                           saved=entry)
        self.assertEqual(len(notes), 1, notes)
        again = ProjectSession(second, slicer_exe=exe)
        self.assertEqual(again.settings["nozzle_temperature"][0], "215")
        self.assertEqual(again.settings["wall_loops"], "5")
        self.assertEqual(again.settings["curr_bed_type"],
                         "Textured PEI Plate")
        self.assertEqual(again.filament_names(), saved["filaments"])
        job = orca_engine.SliceJob(exe, second)
        job.wait(100)
        self.assertEqual(job.status, "done", job.report)

    def test_an_open_project_becomes_like_a_new_one(self):
        sandbox = support.make_sandbox()
        self.addCleanup(shutil.rmtree, sandbox, ignore_errors=True)
        exe = str(support.real_orca_exe())
        printer = "Bambu Lab A1 mini 0.4 nozzle"
        block = sandbox / "block.obj"
        block.write_text(newjob._BLOCK_OBJ)
        wanted = {"name": "Mine", "printer": printer,
                  "process": "0.20mm Standard @BBL A1M",
                  "filaments": ["SUNLU PLA+ @BBL A1M"],
                  "bed_type": "Textured PEI Plate",
                  "changes": {"wall_loops": "5"}}
        # brim_type is in no preset: only the engine knows its default.
        other = {"name": "Old", "printer": printer,
                 "process": "0.16mm Optimal @BBL A1M",
                 "filaments": ["Bambu PETG HF @BBL A1M"],
                 "bed_type": "High Temp Plate",
                 "changes": {"brim_type": "outer_only", "wall_loops": "5",
                             "nozzle_temperature": ["251"]}}
        paths = []
        for saved in (wanted, other):
            paths.append(sandbox / f"{saved['name']}.3mf")
            newjob.create_from_presets(exe, printer, [block], paths[-1],
                                       saved=saved)
        session = ProjectSession(paths[1], slicer_exe=exe)
        self.assertEqual(newjob.use_saved(session, exe, wanted), [])
        session.save()
        new = ProjectSession(paths[0], slicer_exe=exe)
        self.assertEqual(session.settings, new.settings)


if __name__ == "__main__":
    unittest.main()
