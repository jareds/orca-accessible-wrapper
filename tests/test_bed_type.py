"""Tests for choosing the build plate type (Textured PEI, Smooth PEI,
SuperTack, Cool...) on the Adhesion tab - asked for by a blind user in
December 2026: Orca-Accessible-Wrapper showed the plate but could not change it.

Only the values OrcaSlicer's engine was verified to honour are
offered (2026-12-05, docs/log.md): an unknown curr_bed_type is sliced
as a Cool Plate without a word, so offering one would be a trap.

The committed H2C test project has four filaments; the Benchy prints
with filament 2 (PETG HF), which has no Cool Plate temperature.
"""

import json
import shutil
import unittest
import zipfile

import support
import webui
import settings_catalog
from slicer_project import ProjectError
from support import ProjectSession


class Case(unittest.TestCase):

    def setUp(self):
        self.sandbox = support.make_sandbox()
        self.addCleanup(shutil.rmtree, self.sandbox, ignore_errors=True)
        self.project = support.copy_test_project(self.sandbox)

    def session(self):
        return ProjectSession(self.project)


class ListTests(unittest.TestCase):

    def test_every_offered_type_names_a_temperature_key(self):
        for value, words, temp_key in settings_catalog.BED_TYPES:
            self.assertTrue(temp_key.endswith("_plate_temp"), value)
            self.assertTrue(words)

class SessionTests(Case):

    def test_choices_carry_the_filament_temperatures(self):
        s = self.session()
        choices = {v: t for v, _w, t in s.bed_type_choices()}
        self.assertIn("Supertack Plate", choices)
        self.assertEqual(choices["Supertack Plate"],
                         ["40", "60", "60", "40"])
        words = s.bed_temperature_words(choices["Cool Plate"])
        self.assertIn("filament 1: 35 degrees C", words)
        self.assertIn("filament 2: not suitable", words)

    def test_no_choices_without_a_list(self):
        s = ProjectSession(self.project)
        s.bed_types = ()
        self.assertEqual(s.bed_type_choices(), [])

    def test_staging_a_plate_type_labels_it_plainly(self):
        s = self.session()
        staged, note = s.stage_bed_type("Supertack Plate")
        self.assertTrue(staged)
        self.assertEqual(note, "")
        change = s.pending[0]
        self.assertEqual(change["label"], "Build plate type")
        self.assertEqual(change["new"], "Supertack Plate")

    def test_the_current_type_stages_nothing(self):
        s = self.session()
        staged, _note = s.stage_bed_type("Textured PEI Plate")
        self.assertFalse(staged)
        self.assertEqual(s.pending, [])

    def test_a_plate_the_used_filament_cannot_print_on_is_named(self):
        s = self.session()
        staged, note = s.stage_bed_type("Cool Plate")
        self.assertTrue(staged)
        # Filament 3 has no Cool Plate temperature either, but nothing
        # prints with it, so only filament 2 is named.
        self.assertIn("Filament 2 has no bed temperature", note)
        self.assertNotIn("3", note)

    def test_unknown_values_are_refused(self):
        s = self.session()
        for bad in ("Textured Cool Plate", "Glass", ""):
            with self.assertRaises(ProjectError):
                s.stage_bed_type(bad)

    def test_saved_type_is_project_data_not_a_preset_edit(self):
        s = self.session()
        s.stage_bed_type("High Temp Plate")
        s.save()
        with zipfile.ZipFile(self.project) as z:
            settings = json.loads(z.read("Metadata/project_settings.config"))
        self.assertEqual(settings["curr_bed_type"], "High Temp Plate")
        for slot in settings.get("different_settings_to_system", []):
            self.assertNotIn("curr_bed_type", slot)


class AdhesionTabTests(Case):

    def test_the_chooser_is_on_the_adhesion_tab(self):
        html = webui.render_curated_tab(self.session(), "adhesion",
                                        settings_catalog.ADHESION)
        self.assertIn('<select id="f-bed_type" name="bed_type"', html)
        self.assertIn('<option value="Textured PEI Plate" selected>', html)
        self.assertIn("Cool Plate SuperTack - bed filament 1: 40 degrees C",
                      html)

    def test_an_unoffered_current_value_is_kept_by_default(self):
        s = self.session()
        s.settings["curr_bed_type"] = "Textured Cool Plate"
        html = webui.render_curated_tab(s, "adhesion",
                                        settings_catalog.ADHESION)
        self.assertIn('<option value="" selected>Current: Textured Cool '
                      'Plate (keep it)</option>', html)

    def test_other_tabs_do_not_show_it(self):
        html = webui.render_curated_tab(self.session(), "quality",
                                        settings_catalog.QUALITY)
        self.assertNotIn('name="bed_type"', html)


if __name__ == "__main__":
    unittest.main()
