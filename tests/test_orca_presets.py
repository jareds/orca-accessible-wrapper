"""Tests for orca_presets.py - OrcaSlicer's preset library.

What must hold: every shipped manufacturer's printers are listed; a
printer is offered the presets OrcaSlicer would offer it; presets
resolve through their own file first; the user's own presets count; and
every key gets the right scope (a wrong scope means the slicer silently
discards an edit).

Hermetic over stub installs (support.make_fake_orca, make_fake_orca25)
and small libraries written here; one class reads the real library when
OrcaSlicer is installed.
"""

import json
import os
import shutil
import unittest
from unittest import mock

import support
import orca_presets as presets

X1C = "Bambu Lab X1 Carbon 0.4 nozzle"
H2C = "Bambu Lab H2C 0.4 nozzle"
CUSTOM = "My Custom Printer 0.4 nozzle"


class Case(unittest.TestCase):

    def setUp(self):
        self.sandbox = support.make_sandbox()
        self.addCleanup(shutil.rmtree, self.sandbox, ignore_errors=True)
        patcher = mock.patch.dict(
            os.environ, {"APPDATA": str(self.sandbox / "AppData")})
        patcher.start()
        self.addCleanup(patcher.stop)

    def library(self, **makers):
        """A 2.4-style install with these makers: {maker: {scope: {name:
        values}}}. Names starting with "base" are building blocks."""
        root = self.sandbox / "Orca"
        for maker, scopes in makers.items():
            for scope, entries in scopes.items():
                folder = root / "resources" / "profiles" / maker / scope
                folder.mkdir(parents=True, exist_ok=True)
                for i, (name, values) in enumerate(entries.items()):
                    data = {"name": name, "instantiation":
                            str(not name.startswith("base")).lower()}
                    data.update(values)
                    (folder / f"{i}.json").write_text(
                        json.dumps(data), encoding="utf-8")
        return root / "orca-slicer"

    def user_preset(self, scope, name, **values):
        folder = (self.sandbox / "AppData" / "OrcaSlicer" / "user"
                  / "default" / scope)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{name}.json").write_text(
            json.dumps({"name": name, **values}), encoding="utf-8")


class LibraryTests(Case):

    def setUp(self):
        super().setUp()
        self.exe = support.make_fake_orca(self.sandbox)

    def test_every_shipped_maker_is_listed(self):
        self.assertEqual(
            [(m, n) for m, _shown, n in presets.makers(self.exe)],
            [("BBL", 2), ("Custom", 1)])
        self.assertEqual(presets.makers(self.exe)[0][1], "Bambu Lab")
        self.assertEqual(presets.printers(self.exe, "BBL"), [H2C, X1C])
        self.assertEqual(presets.printers(self.exe, "Custom"), [CUSTOM])
        self.assertEqual(presets.library_problem(self.exe), "")

    def test_building_blocks_are_not_listed(self):
        names = presets.list_presets(self.exe, "process")
        self.assertIn("Test Strength @BBL H2C", names)
        self.assertNotIn("fdm_process_common", names)

    def test_resolve_merges_the_inheritance_chain(self):
        merged = presets.resolve_preset(self.exe, "process",
                                        "Test Strength @BBL H2C")
        self.assertEqual(merged["wall_loops"], "6")      # child wins
        self.assertEqual(merged["enable_support"], "0")  # inherited
        self.assertNotIn("inherits", merged)             # meta dropped

    def test_an_unknown_preset_is_named(self):
        with self.assertRaises(presets.ProfileError) as ctx:
            presets.resolve_preset(self.exe, "process", "No Such Preset")
        self.assertIn("No Such Preset", str(ctx.exception))

    def test_scopes_come_from_the_library(self):
        for key, scope in (("wall_loops", "process"),
                           ("nozzle_temperature", "filament"),
                           ("machine_max_speed_x", "machine")):
            self.assertEqual(presets.scope_of(self.exe, key), scope)

    def test_choices_are_filtered_to_the_printer(self):
        found = presets.preset_choices(self.exe, X1C)
        self.assertEqual(found["process"],
                         ["0.20mm Standard @BBL X1C", "My Orca draft"])
        self.assertEqual(found["filament"], ["Bambu PLA Matte @BBL X1C"])
        self.assertEqual(found["machine"], [H2C, X1C, CUSTOM])

    def test_an_unknown_printer_is_offered_everything(self):
        found = presets.preset_choices(self.exe, "Some Future Printer")
        self.assertIn("0.20mm Standard @BBL H2C", found["process"])
        self.assertIn("0.20mm Standard @BBL X1C", found["process"])

    def test_no_library_says_so(self):
        gone = self.sandbox / "nowhere" / "orca-slicer"
        self.assertEqual(presets.makers(gone), [])
        self.assertIn("was not found", presets.library_problem(gone))
        self.assertEqual(presets.list_presets(None, "process"), [])
        with self.assertRaises(presets.ProfileError):
            presets.resolve_preset(None, "process", "anything")


class ScopeFallbackTests(unittest.TestCase):

    def test_without_a_library_the_prefix_decides(self):
        for key, scope in (("nozzle_temperature", "filament"),
                           ("fan_max_speed", "filament"),
                           ("machine_max_speed_x", "machine"),
                           ("nozzle_diameter", "machine"),
                           ("wall_loops", "process")):
            self.assertEqual(presets.scope_of(None, key), scope)


class SeveralMakersTests(Case):

    def test_a_parent_is_taken_from_the_childs_own_maker(self):
        # Building blocks of the same name differ between makers.
        exe = self.library(
            Alpha={"filament": {"base_pla": {"nozzle_temperature": ["200"]}}},
            Beta={"filament": {"base_pla": {"nozzle_temperature": ["230"]},
                               "Beta PLA": {"inherits": "base_pla"}}})
        self.assertEqual(presets.resolve_preset(
            exe, "filament", "Beta PLA")["nozzle_temperature"], ["230"])

    def test_the_shared_filaments_fit_every_maker(self):
        exe = self.library(
            Alpha={"machine": {"Alpha One 0.4 nozzle": {}},
                   "process": {"0.20mm Standard @Alpha": {}},
                   "filament": {"Alpha PLA": {
                       "compatible_printers": ["Alpha Two 0.4 nozzle"]}}},
            Beta={"filament": {"Beta PLA": {}}},
            OrcaFilamentLibrary={"filament": {
                "Generic PETG @System": {}, "Generic PLA @System": {}}})
        self.assertEqual(
            presets.fitting_presets(exe, "filament", "Alpha One 0.4 nozzle"),
            ["Generic PETG @System", "Generic PLA @System"])
        self.assertEqual(
            presets.default_presets(exe, "Alpha One 0.4 nozzle"),
            ("0.20mm Standard @Alpha", "Generic PLA @System"))

    def test_defaults_that_do_not_fit_are_replaced(self):
        printer = "Alpha One 0.6 nozzle"
        fits = {"compatible_printers": [printer]}
        other = {"compatible_printers": ["Alpha One 0.4 nozzle"]}
        exe = self.library(Alpha={
            "machine": {printer: {
                "default_print_profile": "0.20mm Standard @Alpha",
                "default_filament_profile": ["Alpha PETG @0.4"]}},
            "process": {"0.20mm Standard @Alpha": other,
                        "0.30mm Draft @Alpha 0.6": fits,
                        "0.30mm Standard @Alpha 0.6": fits},
            "filament": {"Alpha PETG @0.4": other, "Alpha PETG @0.6": fits,
                         "Alpha PLA @0.6": fits}})
        self.assertEqual(presets.default_presets(exe, printer),
                         ("0.30mm Standard @Alpha 0.6", "Alpha PETG @0.6"))

    def test_conditions_are_followed(self):
        # The form Prusa's profiles use in OrcaSlicer 2.5.4.
        when = {"compatible_printers_condition":
                "printer_notes=~/.*MK4S.*/ and nozzle_diameter[0]==0.4 "
                "and printer_notes!~/.*HF_NOZZLE.*/"}
        exe = self.library(Prusa={
            "machine": {
                "MK4S 0.4": {"printer_notes": "MODEL_MK4S\nx",
                             "nozzle_diameter": ["0.4"]},
                "MK4S 0.6": {"printer_notes": "MODEL_MK4S\nx",
                             "nozzle_diameter": ["0.6"]},
                "MK4S HF 0.4": {"printer_notes": "MODEL_MK4S\nHF_NOZZLE",
                                "nozzle_diameter": ["0.4"]}},
            "process": {"0.20mm Speed": when, "0.32mm Any": {}}})
        self.assertEqual(presets.fitting_presets(exe, "process", "MK4S 0.4"),
                         ["0.20mm Speed", "0.32mm Any"])
        for name in ("MK4S 0.6", "MK4S HF 0.4"):
            self.assertEqual(presets.fitting_presets(exe, "process", name),
                             ["0.32mm Any"], name)

    def test_a_missing_parent_is_named(self):
        exe = self.library(Alpha={"process": {"P": {"inherits": "gone"}}})
        with self.assertRaises(presets.ProfileError) as ctx:
            presets.resolve_preset(exe, "process", "P")
        self.assertIn("gone", str(ctx.exception))


class UserPresetTests(Case):
    """Presets the user saved: no "instantiation" flag, and "inherits"
    leads into the system library or to another user preset."""

    def setUp(self):
        super().setUp()
        self.exe = support.make_fake_orca(self.sandbox)
        self.user_preset("filament", "My PLA",
                         inherits="Bambu PLA Matte @BBL H2C",
                         nozzle_temperature=["215"])
        self.user_preset("filament", "My PLA hotter", inherits="My PLA",
                         fan_max_speed=["80"])
        self.user_preset("machine", "My X1C", inherits=X1C)

    def test_they_are_listed_per_scope(self):
        self.assertEqual(presets.list_user_presets("filament"),
                         ["My PLA", "My PLA hotter"])
        self.assertEqual(presets.list_user_presets("process"),
                         ["My Orca draft"])

    def test_they_resolve_through_each_other_into_the_library(self):
        merged = presets.resolve_preset(self.exe, "filament",
                                        "My PLA hotter")
        self.assertEqual(merged["fan_max_speed"], ["80"])
        self.assertEqual(merged["nozzle_temperature"], ["215"])
        merged = presets.resolve_preset(self.exe, "filament", "My PLA")
        self.assertEqual(merged["fan_max_speed"], ["100"])

    def test_a_saved_printer_fits_what_its_parent_fits(self):
        self.assertTrue(presets.is_printer(self.exe, "My X1C"))
        self.assertFalse(presets.is_printer(self.exe, "Toaster"))
        self.assertEqual(
            presets.default_presets(self.exe, "My X1C"),
            ("0.20mm Standard @BBL X1C", "Bambu PLA Matte @BBL X1C"))

    def test_no_user_folder_means_empty_lists_not_errors(self):
        os.environ["APPDATA"] = str(self.sandbox / "NoSuchAppData")
        self.assertEqual(presets.list_user_presets("filament"), [])


class ShippedFolderTests(unittest.TestCase):
    """Where an install keeps the library, relative to its program."""

    def check(self, exe, where):
        root = support.make_sandbox()
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        (root / where).mkdir(parents=True)
        self.assertEqual(root / where,
                         presets.shipped_profiles(str(root / exe)))

    def test_beside_the_program(self):
        self.check("orca-slicer", "resources/profiles")

    def test_program_in_bin(self):
        self.check("bin/orca-slicer", "resources/profiles")

    def test_linux_package(self):
        self.check("bin/orca-slicer", "share/OrcaSlicer/profiles")

    def test_no_program(self):
        self.assertIsNone(presets.shipped_profiles(None))


@unittest.skipUnless(support.real_orca_exe(), "OrcaSlicer not installed")
class RealLibraryTests(unittest.TestCase):
    """The installed library, read only: every printer must be usable."""

    def test_every_printer_gets_presets_that_resolve(self):
        exe = str(support.real_orca_exe())
        makers = presets.makers(exe)
        self.assertGreater(len(makers), 50)
        problems = []
        for maker, _shown, _count in makers:
            for printer in presets.printers(exe, maker):
                process, filament = presets.default_presets(exe, printer)
                if not process or not filament:
                    problems.append(printer)
                    continue
                for scope, name in (("machine", printer),
                                    ("process", process),
                                    ("filament", filament)):
                    self.assertTrue(presets.resolve_preset(exe, scope, name))
        self.assertEqual(problems, [])

    def test_the_a1_mini_gets_its_own_presets(self):
        exe = str(support.real_orca_exe())
        printer = "Bambu Lab A1 mini 0.4 nozzle"
        self.assertEqual(presets.default_presets(exe, printer),
                         ("0.20mm Standard @BBL A1M",
                          "Bambu PLA Basic @BBL A1M"))
        for name in presets.fitting_presets(exe, "process", printer):
            self.assertIn("@BBL A1M", name)


if __name__ == "__main__":
    unittest.main()
