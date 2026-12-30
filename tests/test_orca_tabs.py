"""Our tabs against the ones OrcaSlicer has its print settings on.

app/orca_tabs.json holds OrcaSlicer's own layout, read from its source
code by scripts/read_orca_tabs.py."""

import importlib.util
import json
import re
import shutil
import sys
import unittest

import support
import orca_presets
import settings_catalog as sc
import webui
from support import ProjectSession

SCRIPTS = support.REPO_ROOT / "scripts"
ORCA = json.loads((support.APP_DIR / "orca_tabs.json")
                  .read_text(encoding="utf-8"))
NEWEST_PROJECT = (support.REPO_ROOT / "testdata"
                  / "blind-benchy-and-three-slabs-on-three-plates-built-by-"
                    "orcaslicer-2.5.4.3mf")
# Settings that only Bambu Studio has.
NOT_ORCAS = {"smooth_speed_discontinuity_area", "smooth_coefficient"}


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


def our_tab(tab, group):
    return "adhesion" if group in ("Brim", "Skirt", "Raft") else tab.lower()


class TabTests(unittest.TestCase):
    def test_the_layout_is_that_of_the_orcaslicer_we_install(self):
        self.assertEqual(
            ORCA["version"], script("install_orca_linux").VERSION,
            "run scripts/read_orca_tabs.py for the new OrcaSlicer")

    def test_every_setting_is_on_orcaslicers_tab(self):
        ours = {tab_id for tab_id, _name, _entries in sc.TABS}
        for tab, groups in ORCA["tabs"].items():
            for group, keys in groups.items():
                self.assertIn(our_tab(tab, group), ours)
                for key in keys:
                    self.assertEqual(sc.tab_for(key), our_tab(tab, group),
                                     key)
                    self.assertEqual(orca_presets.scope_of(None, key),
                                     "process", key)

    def test_the_settings_shown_first_are_on_orcaslicers_tab_too(self):
        for tab_id, _name, entries in sc.TABS:
            for key, *_rest in entries:
                if key not in NOT_ORCAS:
                    self.assertTrue(sc.is_print_setting(key), key)
                self.assertEqual(sc.tab_for(key), tab_id, key)

    def test_every_editor_tab_has_its_settings(self):
        shown = [tab_id for tab_id, _name in webui.EDITOR_TABS]
        for tab_id, name, _entries in sc.TABS:
            self.assertIn((tab_id, name), webui.EDITOR_TABS)
            self.assertIn(tab_id, shown)


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sandbox = support.make_sandbox()
        project = cls.sandbox / "project.3mf"
        shutil.copy2(NEWEST_PROJECT, project)
        cls.session = ProjectSession(project)
        cls.pages = {tab_id: webui.render_curated_tab(
            cls.session, tab_id, entries)
            for tab_id, _name, entries in sc.TABS}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.sandbox, ignore_errors=True)

    def test_every_print_setting_can_be_reached_from_its_tab(self):
        flushing = webui.render_flushing_page(self.session)
        for tab, groups in ORCA["tabs"].items():
            for group, keys in groups.items():
                html = self.pages[our_tab(tab, group)]
                for key in keys:
                    if key not in self.session.settings:
                        continue
                    if key in sc.FLUSHING_PAGE_KEYS:
                        self.assertIn('href="/project/flushing"', html)
                        self.assertIn(f'id="f-{key}"', flushing)
                        continue
                    self.assertTrue(f'id="f-{key}"' in html
                                    or f'"/project/setting/{key}"' in html,
                                    f"{key} is missing on {tab}")

    def test_the_rest_is_under_orcaslicers_headings_in_its_order(self):
        headings = re.findall(r"<h4>(.*?) \(\d+\)</h4>",
                              self.pages["strength"])
        self.assertEqual(headings, ["Walls", "Top/bottom shells", "Infill",
                                    "Advanced", "Not shown in OrcaSlicer"])

    def test_a_tab_without_fields_has_no_empty_form(self):
        html = self.pages["multimaterial"]
        self.assertNotIn('action="/project/multimaterial"', html)
        self.assertIn("Filament for Features", html)


class ReadingTests(unittest.TestCase):
    def test_the_way_orcaslicer_writes_its_tabs(self):
        self.assertEqual(script("read_orca_tabs").read('''
void TabPrint::build()
{
    auto page = add_options_page(L("Quality"), "icon");
        auto optgroup = page->new_optgroup(L("Layer height"), L"icon");
        optgroup->append_single_option_line("layer_height","link");
        //optgroup->append_single_option_line("gone");
        optgroup = page->new_optgroup(L("Empty"), L"icon");
    page = add_options_page(L("Others"), "icon");
        optgroup = page->new_optgroup(L("Skirt"), L"icon", 15);
        Option option = optgroup->get_option("skirt_loops");
        optgroup->append_single_option_line(option);
        line.append_option(optgroup->get_option("layer_height"));
}
void TabFilament::build()
{
    optgroup->append_single_option_line("filament_type");
}
'''), {"Quality": {"Layer height": ["layer_height"]},
       "Others": {"Skirt": ["skirt_loops"]}})


if __name__ == "__main__":
    unittest.main()
