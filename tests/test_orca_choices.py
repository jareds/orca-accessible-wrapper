"""Our dropdowns against the choices OrcaSlicer itself offers.

A dropdown is the only way to a setting's values, on its tab and on All
settings, so a choice missing from it cannot be reached at all.
orca_choices.json holds OrcaSlicer's own lists, read from its source code
by scripts/read_orca_choices.py."""

import importlib.util
import json
import sys
import unittest

import support
import settings_catalog as sc
import webui

SCRIPTS = support.REPO_ROOT / "scripts"
ORCA = json.loads((support.REPO_ROOT / "tests" / "orca_choices.json")
                  .read_text(encoding="utf-8"))
CHOICES = ORCA["choices"]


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

    def test_every_choice_has_its_own_words(self):
        for key, entry in sc._CURATED_BY_KEY.items():
            words = [w for _v, w in entry[5] or ()]
            self.assertEqual(len(words), len(set(words)), key)

    def test_another_slicers_value_is_explained_not_offered(self):
        _control, options = sc.control_for("sparse_infill_pattern", "grid")
        for value in sc.FOREIGN_VALUES:
            self.assertNotIn(value, [v for v, _w in options])
        html = webui._control_html("sparse_infill_pattern", "zig-zag",
                                   "select", options)
        self.assertIn('value="zig-zag" selected>Current value: zig-zag - '
                      "OrcaSlicer reads it as Rectilinear", html)

    def test_names_for_questions(self):
        self.assertEqual(sc.option_name("sparse_infill_pattern",
                                        "3dhoneycomb"), "3D honeycomb")
        self.assertEqual(sc.option_name("sparse_infill_pattern", "new"),
                         "new")


class ReadingTests(unittest.TestCase):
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
"""), {"a": {"x": "The X", "y": "The Y"}, "b": {"x": "The X", "y": "The Y"},
       "c": {"left": "left", "right": "right"}})


if __name__ == "__main__":
    unittest.main()
