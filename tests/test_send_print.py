"""Sending a sliced file to Bambuddy, played by tests/fake_bambuddy.py."""

import json
import re
import sys
import threading
import unittest
import zipfile
from unittest import mock

import support
import bambuddy
import config_store
import diagnostics
import orca_engine
import send_print
import server
from fake_bambuddy import KEY, FakeBambuddy, tray
from test_bambuddy import ConnectionCase

ORANGE = {"slot": 1, "material": "PLA", "colour": "#F2754E", "grams": 1}


class WordsTests(unittest.TestCase):

    def test_models_are_the_same_by_any_name(self):
        for names in (("Bambu Lab A1 mini", "A1 Mini", "N1", "A1M"),
                      ("Bambu Lab X1 Carbon", "X1C", "BL-P001"),
                      ("Bambu Lab H2D Pro", "H2D Pro", "O1E"),
                      ("Bambu Lab A1", "A1", "N2S")):
            self.assertEqual(len({send_print.model_id(n) for n in names}), 1,
                             names)
        self.assertNotEqual(send_print.model_id("A1"),
                            send_print.model_id("A1 mini"))

    def test_a_missing_model_fits_nothing(self):
        self.assertEqual(send_print.fitting_printers(
            [{"model": ""}, {"model": None}], ""), [])
        self.assertEqual(send_print.fitting_printers(
            [{"model": ""}], "Bambu Lab A1"), [])

    def test_colours_have_names(self):
        for colour, word in (("#F2754E", "orange"), ("FFFFFFFF", "white"),
                             ("000000FF", "black"), ("00000000", ""),
                             ("", ""), (None, ""), ("nonsense", "")):
            self.assertEqual(send_print.colour_word(colour), word, colour)

    def test_names_that_the_memory_card_takes(self):
        self.assertEqual(send_print.upload_name('a/b:"c"?'),
                         "a_b__c__.gcode.3mf")
        self.assertEqual(send_print.upload_name(" .. "), "print.gcode.3mf")
        self.assertLessEqual(
            len(send_print.upload_name("š" * 300).encode("utf-8")), 200)


class SlotTests(unittest.TestCase):

    def test_bambuddys_numbers(self):
        status = {"ams": [
            {"id": 0, "ams_type": 1, "tray": [tray(3, "PLA", "")]},
            {"id": 1, "ams_type": 3, "tray": [tray(2, "PLA", "")]},
            {"id": 6, "ams_type": 5, "tray": [tray(1, "PLA", "")]},
            {"id": 129, "ams_type": 4, "tray": [tray(0, "PLA", "")]}]}
        self.assertEqual([p["id"] for p in send_print.slots(status)],
                         [3, 6, 25, 129, 254])
        self.assertEqual(send_print.slots(status)[1]["label"],
                         "AMS 2, slot 3")

    def suggest(self, filaments, *trays):
        return send_print.suggest(filaments, send_print.slots(
            {"ams": [{"id": 0, "tray": list(trays)}]}))

    def test_material_comes_before_colour(self):
        self.assertEqual(self.suggest(
            [ORANGE], tray(0, "PETG", "F2754EFF"), tray(1, "PLA", "0000FFFF"),
            tray(2, "PLA", "F07050FF")), {1: 2})
        self.assertEqual(self.suggest(
            [ORANGE], tray(0, "PETG", "F2754EFF"),
            tray(1, "PLA", "0000FFFF")), {1: 1})

    def test_no_guess_without_the_material(self):
        self.assertEqual(self.suggest([ORANGE], tray(0, "PETG", "F2754EFF"),
                                      tray(1, "", "")), {})

    def test_an_empty_slot_is_never_suggested(self):
        gone = {**tray(0, "PLA", "F2754EFF"), "exists": False}
        self.assertEqual(self.suggest([ORANGE], gone), {})

    def test_two_filaments_do_not_share_a_slot(self):
        white = {**ORANGE, "slot": 3, "colour": "#FFFFFF"}
        self.assertEqual(self.suggest(
            [ORANGE, white], tray(0, "PLA", "FFFFFFFF"),
            tray(1, "PLA", "00FF00FF")), {3: 0, 1: 1})

    def test_the_mapping_has_a_place_for_unused_filaments(self):
        self.assertEqual(send_print.ams_mapping({2: 0, 4: 254}),
                         [-1, 0, -1, 254])


class SendTests(ConnectionCase):

    MODEL = "Bambu Lab A1 mini"

    def setUp(self):
        super().setUp()
        self.projects.mkdir()
        self.project = support.copy_test_project(self.projects)
        self.request("POST", "/open", path=str(self.project))
        script = support.make_fake_orca_engine(self.sandbox)
        patch = mock.patch.object(
            orca_engine, "build_command", lambda _e, _p, _n, out:
            [sys.executable, str(script), out, "success"])
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(server.state.update, session=None, slice_job=None)
        self.post("save")
        self.slice()

    def slice(self, model=MODEL, plate="0"):
        self.request("POST", "/project/slice", plate=plate)
        self.job = server.state["slice_job"]
        self.job.wait(30)
        with zipfile.ZipFile(self.job.output_file(), "a") as z:
            z.writestr("Metadata/project_settings.config", json.dumps(
                {"printer_model": model, "curr_bed_type": "Textured PEI Plate",
                 "filament_settings_id": ["SUNLU PLA+ @BBL A1M"]}))

    def page(self, url="/project/bambuddy?plate=1"):
        where, body = self.get(url)
        self.assertIsNone(where, where)
        return body

    def token(self, body):
        return re.search(r'name="token" value="([^"]+)"', body)[1]

    def send(self, action="wait", body=None, **form):
        body = body or self.page()
        return self.request("POST", "/project/bambuddy", action=action,
                            token=self.token(body),
                            **{"filament-1": "2", **form})

    # ---------------------------------------------------- the page before

    def test_without_an_address_nothing_offers_to_send(self):
        self.assertIn("Send to Bambuddy", self.get("/project/slice-report")[1])
        self.request("POST", "/bambuddy", action="remove")
        self.assertNotIn("Bambuddy", self.get("/project/slice-report")[1])
        self.assertTrue(self.get("/project/bambuddy")[0]
                        .startswith("/bambuddy"))

    def test_the_page_says_everything_and_sends_nothing(self):
        body = self.page()
        for text in ("Nothing has been sent yet", "blind-benchy.gcode.3mf",
                     "Mini, A1 Mini", "Plate: 1", "Textured PEI Plate",
                     "2 hours 49 minutes", "132.5 g", "SUNLU PLA+ @BBL A1M",
                     "AMS slot 1: PLA, white",
                     "AMS slot 2: PETG, black (different material)",
                     "AMS slot 4: empty", "External spool: "):
            self.assertIn(text, body)
        self.assertIn('<label for="filament-1">', body)
        self.assertIn('id="btn-send-print"', body)
        self.assertIn('id="btn-send-wait"', body)
        self.assertNotIn("Please note", body)
        self.assertEqual({m for m, _p, _k in self.fake.requests}, {"GET"})
        self.assertNotIn(KEY, body)

    def test_the_best_slot_is_chosen_already(self):
        trays = self.fake.status["ams"][0]["tray"]
        trays[2] = tray(2, "PLA", "50E040FF")    # the file wants green
        self.assertRegex(self.page(), r'value="2" selected>AMS slot 3: PLA, '
                                      r"\w+( \w+)? \(same material and colour")

    def test_nothing_is_chosen_when_nothing_matches(self):
        self.fake.status["ams"] = []
        body = self.page()
        self.assertIn('<option value="">Choose where it comes from', body)
        self.assertNotIn(" selected", body)

    def test_notes(self):
        self.fake.status.update(
            state="RUNNING", awaiting_plate_clear=True,
            nozzles=[{"nozzle_diameter": "0.2"}])
        body = self.page()
        self.assertIn("busy with another print", body)
        self.assertIn("plate has been cleared", " ".join(body.split()))

    def test_another_nozzle_is_pointed_out(self):
        plate = {"nozzle": "0.4"}
        status = {"nozzles": [{"nozzle_diameter": "0.2"}]}
        self.assertEqual(send_print.other_nozzle(plate, status), "0.2")
        self.assertEqual(send_print.other_nozzle(plate, {}), "")

    def test_one_of_several_fitting_printers_is_chosen(self):
        self.fake.printers += [
            {"id": 2, "name": "Other mini", "model": "N1"},
            {"id": 3, "name": "Big one", "model": "X1C"}]
        body = self.page()
        self.assertIn("Which printer", body)
        self.assertIn("Other mini", body)
        self.assertNotIn("Big one", body)
        body = self.page("/project/bambuddy?plate=1&printer=2")
        self.assertIn("Other mini, N1", body)
        self.send(body=body)
        self.assertEqual(self.fake.queue[0]["printer_id"], 2)

    # ------------------------------------------------------- refusals

    def refused(self, text):
        body = self.page()
        self.assertIn("cannot be sent to Bambuddy now", body)
        self.assertIn(text, body)
        self.assertNotIn('name="token"', body)

    def test_a_file_for_another_model_is_refused(self):
        self.slice(model="Bambu Lab X1 Carbon")
        self.refused("Bambuddy has no such printer")
        self.slice(model="")
        self.refused("Bambuddy has no such printer")

    def test_a_printer_without_a_model_is_named(self):
        self.fake.printers[0]["model"] = None
        self.refused("no model set in Bambuddy")

    def test_a_file_older_than_the_last_save_is_refused(self):
        body = self.page()
        self.request("POST", "/project/strength", wall_loops="9")
        self.assertIn("changes that are not saved", self.page())
        self.request("POST", "/project/save")
        self.assertEqual(server.state["session"].pending, [])
        self.refused("saved after it was sliced")
        where, _b = self.send(body=body)
        self.assertIn("Nothing was sent.", where)
        self.assertEqual((self.fake.files, self.fake.queue), ({}, []))
        self.slice()
        self.assertIn("Nothing has been sent yet", self.page())
        self.assertIn("Nothing was sent.", self.send(body=body)[0])
        self.assertEqual(self.fake.files, {})

    def test_two_nozzles_and_no_connection(self):
        self.fake.status["connected"] = False
        self.refused("no connection to Mini")
        self.fake.printers[0]["nozzle_count"] = 2
        self.refused("two nozzles")

    def test_bambuddy_is_away(self):
        self.fake.close()
        self.refused("could not be reached")

    # -------------------------------------------------------- sending

    def test_send_and_wait(self):
        where, _b = self.send("wait")
        self.assertIn("It waits until you start it in Bambuddy", where)
        (name, data), = self.fake.files.values()
        self.assertEqual(name, "blind-benchy.gcode.3mf")
        self.assertEqual(data, self.job.output_file().read_bytes())
        self.assertEqual(self.fake.queue, [{
            "library_file_id": 70, "printer_id": 1, "plate_id": 1,
            "ams_mapping": [2], "use_ams": True, "manual_start": True}])
        self.assertNotIn(KEY, where + diagnostics.read_recent())

    def test_send_and_print(self):
        where, _b = self.send("print")
        self.assertIn("starts it when the printer is ready", where)
        self.assertIs(self.fake.queue[0]["manual_start"], False)

    def test_bambuddy_can_insist_on_waiting(self):
        self.fake.review = True
        self.assertIn("does not start by itself", self.send("print")[0])

    def test_only_the_print_button_prints(self):
        self.send("anything")
        self.assertIs(self.fake.queue[0]["manual_start"], True)

    def test_every_slot_can_be_chosen(self):
        self.send(**{"filament-1": "3"})     # empty
        self.send(**{"filament-1": "1"})     # another material
        self.send(**{"filament-1": "254"})   # outside the AMS
        self.assertEqual([(q["ams_mapping"], q["use_ams"])
                          for q in self.fake.queue],
                         [([3], True), ([1], True), ([254], False)])

    def test_a_missing_choice_is_asked_for(self):
        for answer in ("", "77"):
            where, body = self.send(**{"filament-1": answer})
            self.assertIsNone(where)
            self.assertIn('aria-invalid="true" autofocus', body)
            self.assertIn("Choose where this filament comes from", body)
        self.assertEqual(self.fake.files, {})
        self.assertIn("is in Bambuddy's queue", self.send(body=body)[0])

    def test_two_presses_send_once(self):
        self.fake.delay = 0.5
        body, results = self.page(), []
        threads = [threading.Thread(target=lambda: results.append(
            self.send("print", body=body)[0])) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(self.fake.queue), 1)
        self.assertEqual(sum("Nothing was sent a second time" in r
                             for r in results), 1)
        self.assertTrue(all("is in Bambuddy's queue" in r for r in results))

    def test_an_unknown_page_sends_nothing(self):
        where, _b = self.request("POST", "/project/bambuddy", token="x",
                                 action="print")
        self.assertIn("Nothing was sent", where)
        self.assertEqual(self.fake.files, {})

    def test_one_plate_of_several_keeps_its_number_for_the_user(self):
        self.job.plate = 3
        body = self.page()
        self.assertIn("Plate: 3", body)
        self.send(body=body)
        self.assertEqual(self.fake.files[70][0],
                         "blind-benchy-plate-3.gcode.3mf")
        self.assertEqual(self.fake.queue[0]["plate_id"], 1)

    # ------------------------------------------------- when it goes wrong

    def test_no_permission(self):
        self.fake.permissions.remove("can_queue")
        where, _b = self.send("print")
        self.assertIn("in Bambuddy's library, but not in the queue", where)
        self.assertIn("allow the key Manage Queue", where)
        self.fake.permissions.remove("can_manage_library")
        where, _b = self.send("print")
        self.assertIn("Nothing was sent.", where)
        self.assertIn("allow the key Manage Library", where)

    def test_bambuddys_own_reason_is_passed_on(self):
        self.fake.instead["/api/v1/queue/"] = (
            400, {}, b'{"detail": "Budget is used up"}')
        self.assertIn("Budget is used up", self.send()[0])

    def test_a_lost_answer_is_not_tried_again(self):
        self.fake.hang_up.add("/api/v1/queue/")
        where, _b = self.send("print")
        self.assertIn("Whether it is also in the queue is not known", where)
        self.assertIn("may print twice", where)
        self.assertEqual(len(self.fake.queue), 1)
        self.assertEqual(sum(m == "POST" for m, _p, _k in self.fake.requests),
                         2)

    def test_an_error_after_queueing_is_not_called_a_no(self):
        self.fake.instead["/api/v1/queue/"] = (500, {}, b"")
        self.assertIn("is not known", self.send("print")[0])

    def test_a_lost_upload_queues_nothing(self):
        self.fake.hang_up.add("/api/v1/library/files")
        where, _b = self.send("print")
        self.assertIn("may not have arrived", where)
        self.assertIn("nothing will print", where)
        self.assertEqual(self.fake.queue, [])

    def test_bambuddy_goes_away_before_sending(self):
        body = self.page()
        self.fake.close()
        self.assertIn("Nothing was sent.", self.send(body=body)[0])


if __name__ == "__main__":
    unittest.main()
