"""Our dropdowns against the choices OrcaSlicer itself offers.

A dropdown is the only way to a setting's values, on its tab and on All
settings, so a choice missing from it cannot be reached at all.
app/orca_choices.json holds OrcaSlicer's own lists, read from its source code
by scripts/read_orca_choices.py."""

import importlib.util
import json
import sys
import unittest

import support
import settings_catalog as sc
import webui
from slicer_project import ProjectSession

SCRIPTS = support.REPO_ROOT / "scripts"
ORCA = json.loads((support.APP_DIR / "orca_choices.json")
                  .read_text(encoding="utf-8"))
CHOICES = ORCA["choices"]
SWITCHES = ORCA["switches"]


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


class DropdownTests(unittest.TestCase):
    def test_the_lists_are_those_of_the_orcaslicer_we_install(self):
        self.assertEqual(
            ORCA["version"], script("install_orca_linux").VERSION,
            "run scripts/read_orca_choices.py for the new OrcaSlicer")

    def test_every_dropdown_offers_exactly_orcaslicers_choices(self):
        checked = 0
        for key, entry in sc._CURATED_BY_KEY.items():
            if entry[4] != "select":
                continue
            with self.subTest(setting=key):
                ours = [value for value, _words in entry[5]]
                self.assertEqual(len(ours), len(set(ours)))
                self.assertEqual(set(CHOICES[key]) - set(ours), set(),
                                 "missing from our dropdown")
                self.assertEqual(set(ours) - set(CHOICES[key]), set(),
                                 "unknown to OrcaSlicer")
            checked += 1
        self.assertGreater(checked, 10)

    def test_every_build_plate_is_offered(self):
        self.assertEqual({value for value, _w, _t in sc.BED_TYPES},
                         set(CHOICES["curr_bed_type"]))

    def test_a_setting_with_choices_is_a_dropdown(self):
        for key, entry in sc._CURATED_BY_KEY.items():
            if key in CHOICES:
                self.assertEqual(entry[4], "select", key)

    def test_every_setting_with_choices_is_a_dropdown_with_all_of_them(self):
        for key, choices in CHOICES.items():
            with self.subTest(setting=key):
                control, options = sc.control_for(key, next(iter(choices)))
                self.assertEqual(control, "select")
                self.assertEqual({v for v, _w in options}, set(choices))
                words = [w for _v, w in options]
                self.assertTrue(all(w.strip() for w in words))
                self.assertEqual(len(words), len(set(words)))

    def test_our_words_belong_to_choices_that_exist(self):
        for key, words in sc._CHOICE_WORDS.items():
            self.assertEqual(set(words) - set(CHOICES[key]), set(), key)

    def test_a_filament_can_leave_the_setting_to_the_printer(self):
        control, options = sc.control_for("filament_z_hop_types", ["nil"])
        self.assertEqual(control, "select")
        self.assertEqual(options[0][0], "nil")
        self.assertEqual({v for v, _w in options[1:]},
                         set(CHOICES["z_hop_types"]))
        self.assertNotIn("nil", dict(sc.control_for("z_hop_types", [])[1]))

    def test_another_slicers_value_is_explained_not_offered(self):
        for key, values in sc._FOREIGN_VALUES.items():
            _control, options = sc.control_for(key, "")
            for value, taken_for in values.items():
                with self.subTest(setting=key, value=value):
                    self.assertNotIn(value, dict(options))
                    self.assertIn(taken_for, dict(options))
        for key, value, words in (
                ("sparse_infill_pattern", "zig-zag", "Rectilinear"),
                ("enable_arc_fitting", "1", "On")):
            control, options = sc.control_for(key, value)
            self.assertIn(
                f'value="{value}" selected>Current value: {value} - '
                f"OrcaSlicer reads it as: {words}<",
                webui._control_html(key, value, control, options))


class SwitchTests(unittest.TestCase):
    """Settings that are only on or off, which wanted a 1 or a 0 typed."""

    def test_every_on_off_setting_is_a_checkbox(self):
        self.assertGreater(len(SWITCHES), 150)
        for key in SWITCHES:
            for value in ("0", "1", ["1", "0"]):
                self.assertEqual(sc.control_for(key, value),
                                 ("checkbox", None), key)

    def test_none_is_left_in_a_project_of_orcaslicer(self):
        session = ProjectSession(support.ORCA_PROJECT)
        ours = [k for k in session.settings if k in SWITCHES]
        self.assertGreater(len(ours), 100)
        self.assertEqual([k for k in ours if sc.control_for(
            k, session.settings[k])[0] != "checkbox"], [])

    def test_our_checkboxes_are_on_off_settings(self):
        ours = {key for key, entry in sc._CURATED_BY_KEY.items()
                if entry[4] == "checkbox"}
        ours |= {entry[0] for entry in sc.FLUSH_TOGGLES}
        # Bambu Studio's; OrcaSlicer does not have it.
        self.assertEqual(ours - set(SWITCHES),
                         {"smooth_speed_discontinuity_area"})

    def test_an_empty_value_is_never_shown_as_off(self):
        for value in ("nil", ["1", "nil"]):
            control, options = sc.control_for("enable_overhang_speed", value)
            self.assertEqual(control, "select")
            self.assertEqual([v for v, _w in options], ["nil", "1", "0"])

    def test_a_filament_can_leave_the_switch_to_the_printer(self):
        for value in (["nil"], ["1"]):
            control, options = sc.control_for("filament_wipe", value)
            self.assertEqual(control, "select")
            self.assertEqual([v for v, _w in options], ["nil", "1", "0"])

    def test_an_odd_value_stays_as_it_is(self):
        for key in ("enable_support", "smooth_speed_discontinuity_area"):
            self.assertEqual(sc.control_for(key, "true"), ("text", None))


class ReadingTests(unittest.TestCase):
    def test_the_ways_orcaslicer_declares_a_switch(self):
        self.assertEqual(script("read_orca_choices").read_switches("""
    def = this->add("b", coBool);
    //def = this->add("gone", coBool);
    def = this->add_nullable("a", coBools);
    def = this->add("c", coInt);
"""), ["a", "b"])

    def test_the_ways_orcaslicer_writes_a_list(self):
        read = script("read_orca_choices").read
        self.assertEqual(read("""
static t_config_enum_values s_keys_map_Side {
    { "left",  sLeft },
    { "right", sRight }
};
    auto first = def = this->add("a", coEnum);
    def->enum_values.push_back("x");
    //def->enum_values.push_back("gone");
    def->enum_values.emplace_back("y");
    def->enum_labels.push_back(L("The X"));
    def->enum_labels.emplace_back("The Y");
    def = this->add("b", coEnum);
    def->enum_values = first->enum_values;
    def = this->add("c", coEnums);
    def->enum_keys_map = &ConfigOptionEnum<Side>::get_enum_values();
    def = this->add("d", coFloat);
    auto add_belt_remap = [this](const char *key) {
        auto def = this->add(key, coEnum);
        def->enum_values  = {"pos", "neg"};
        def->enum_labels  = {L("+X"), L("-X")};
    };
    add_belt_remap("e", L("Remap"));
"""), {"e": {"pos": "+X", "neg": "-X"},
       "a": {"x": "The X", "y": "The Y"}, "b": {"x": "The X", "y": "The Y"},
       "c": {"left": "left", "right": "right"}})


if __name__ == "__main__":
    unittest.main()
