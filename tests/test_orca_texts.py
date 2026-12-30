"""OrcaSlicer's names and explanations, where we have none of our own.

app/orca_texts.json holds them, read from OrcaSlicer's source code by
scripts/read_orca_texts.py."""

import importlib.util
import json
import re
import shutil
import sys
import unittest

import support
import settings_catalog as sc
import webui
from support import ProjectSession

SCRIPTS = support.REPO_ROOT / "scripts"
ORCA = json.loads((support.APP_DIR / "orca_texts.json")
                  .read_text(encoding="utf-8"))
NEWEST_PROJECT = (support.REPO_ROOT / "testdata"
                  / "blind-benchy-and-three-slabs-on-three-plates-built-by-"
                    "orcaslicer-2.5.4.3mf")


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


class TextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sandbox = support.make_sandbox()
        project = cls.sandbox / "project.3mf"
        shutil.copy2(NEWEST_PROJECT, project)
        cls.session = ProjectSession(project)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.sandbox, ignore_errors=True)

    def test_the_texts_are_those_of_the_orcaslicer_we_install(self):
        self.assertEqual(
            ORCA["version"], script("install_orca_linux").VERSION,
            "run scripts/read_orca_texts.py for the new OrcaSlicer")

    def test_no_two_settings_have_the_same_name(self):
        names = {}
        for key in set(self.session.settings) | set(sc.ORCA_TEXTS):
            names.setdefault(sc.label_for(key), []).append(key)
        self.assertEqual({n: k for n, k in names.items() if len(k) > 1}, {})

    def test_nearly_every_setting_has_a_name_and_an_explanation(self):
        settings = self.session.settings
        nameless = [k for k in settings if sc.label_for(k) == k]
        unexplained = [k for k in settings if not sc.help_for(k)]
        # OrcaSlicer has none for these: its own bookkeeping, mostly.
        self.assertLessEqual(len(nameless), 40, nameless)
        self.assertLessEqual(len(unexplained), 65, unexplained)

    def test_our_own_words_come_first(self):
        self.assertEqual(sc.label_for("wall_loops"), "Wall count")
        self.assertIn("outline walls", sc.help_for("wall_loops"))
        self.assertEqual(sc.unit_for("wall_loops"), "walls")
        self.assertEqual(sc.label_for("fan_max_speed"),
                         "Maximum part cooling fan speed")

    def test_our_names_are_for_settings_that_exist(self):
        known = set(sc.ORCA_TEXTS) | set(self.session.settings)
        self.assertEqual(set(sc._NAMES) - known, set())

    def test_a_name_says_what_it_is_without_orcaslicers_heading(self):
        self.assertEqual(sc.label_for("outer_wall_jerk"), "Outer wall jerk")
        self.assertEqual(sc.label_for("support_line_width"),
                         "Support line width")

    def test_units_are_words(self):
        self.assertEqual(sc.unit_for("outer_wall_jerk"), "mm per second")
        self.assertEqual(sc.unit_for("support_angle"), "degrees")
        for key in sc.ORCA_TEXTS:
            self.assertNotRegex(sc.unit_for(key), "[/%\\u00b0\\u2103]"
                                if key not in sc.CURATED_KEYS else "\\u2103",
                                key)

    def test_a_filament_setting_that_replaces_a_printer_setting(self):
        self.assertEqual(sc.label_for("filament_z_hop"),
                         "Z-hop height, for this filament")
        self.assertIn('"nil" means', sc.help_for("filament_z_hop"))
        self.assertEqual(sc.unit_for("filament_z_hop"), "mm")

    def test_the_setting_page_explains_the_setting(self):
        html = webui.render_setting_page(self.session, "support_angle")
        self.assertIn("<h1>Setting: Support pattern angle (support_angle)",
                      html)
        self.assertIn("rotate the support pattern", html)
        self.assertIn("Unit: degrees.", html)
        # Short enough to be read out with the field.
        self.assertIn('aria-describedby="about"', html)

    def test_a_long_explanation_is_not_read_out_with_the_field(self):
        html = webui.render_setting_page(self.session,
                                         "max_volumetric_extrusion_rate_slope")
        self.assertIn('<div id="about"><p>', html)
        self.assertNotIn("aria-describedby", html)

    def test_an_objects_page_has_the_start_and_links_to_the_rest(self):
        objectid = self.session.objects()[0]["id"]
        html = webui.render_object_page(self.session, objectid,
                                        q="gap_fill_target")
        hint = re.search(r'id="h-obj-gap_fill_target">(.*?)</p>', html)[1]
        self.assertTrue(hint.startswith("Enables gap fill"), hint)
        self.assertLess(len(hint), webui.SHORT_HELP + 100)
        self.assertIn('<a href="/project/setting/gap_fill_target">All about '
                      "Apply gap fill</a>", html)

    def test_settings_are_found_by_orcaslicers_name(self):
        html = webui.render_all_tab(self.session, "scarf joint")
        self.assertIn('"/project/setting/seam_slope_type"', html)


class ReadingTests(unittest.TestCase):
    def test_the_ways_orcaslicer_writes_a_text(self):
        self.assertEqual(script("read_orca_texts").read(r'''
static std::vector<std::string> filament_extruder_override_keys = {
    "filament_lift"
};
void PrintConfigDef::init_common_params()
{
    def = this->add("lift", coFloats);
    def->label = L("Height");
    //def->tooltip = L("An old text");
    def->tooltip = L("Say \"up\"; it's // not a comment.\n\n"
                     "Second part." /* a note */);
    def->sidetext = L(u8"\u2103" /* C */);
    def = this->add("hidden", coBool);
    auto def_wall = def = this->add("wall", coFloat);
    def_wall->label = L("Speed");
    def_wall->full_label = L("Wall speed");
    def->sidetext = L_CONTEXT("s", "second");
    const std::vector<AxisDefault> axes;
        for (const AxisDefault &axis : axes) {
            def = this->add("max_speed_" + axis.name, coFloats);
            def->full_label = (boost::format("Top %1%") % axis_upper).str();
        }
}
void PrintConfigDef::init_sla_params()
{
    def = this->add("resin", coFloat);
    def->label = L("Resin");
}
'''), {"lift": {"name": "Height", "unit": "\u2103",
                "help": 'Say "up"; it\'s // not a comment.\n\nSecond part.'},
       "wall": {"name": "Wall speed", "unit": "s"},
       "max_speed_x": {"name": "Top X"}, "max_speed_y": {"name": "Top Y"},
       "max_speed_z": {"name": "Top Z"}, "max_speed_e": {"name": "Top E"},
       "filament_lift": {"overrides": "lift"}})


if __name__ == "__main__":
    unittest.main()
