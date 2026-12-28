"""Tests for OrcaSlicer 2.5's packed presets (orca_opc.py) and the
preset library reading them (orca_presets.py).

Three levels: the reader against files built byte for byte by
support.opc_bytes; a fake OrcaSlicer 2.5 install (support.
make_fake_orca25) driving the preset library, project builder and
preset switching; and - when OrcaSlicer 2.5 is installed on this
machine - its real BBL.opc, never modified.
"""

import json
import os
import shutil
import unittest
from pathlib import Path
from unittest import mock

import support
from support import (OPC_BOOL, OPC_ENUM, OPC_FLOAT, OPC_FLOAT_OR_PERCENT,
                     OPC_INT, OPC_NIL, OPC_PERCENT, OPC_POINT, OPC_POINT3,
                     OPC_STRING, OPC_VECTOR, A1, A1M)

import edit_bambu_3mf as engine
import orca_opc
import newjob
import orca_presets
import orca_program

TESTDATA = support.TEST_PROJECT.parent
ORCA_SPECIMEN = (TESTDATA / "blind-benchy-x1c-built-by-accessslice-from-"
                 "orcaslicer-presets.3mf")
# The install's copy (read only): the suite never reads the real
# %APPDATA% (see support.py).
_REAL_ORCA = orca_program.detect_exe()
REAL_BBL_OPC = (Path(_REAL_ORCA).parent / "resources" / "profiles"
                / "BBL.opc") if _REAL_ORCA else Path("missing-orca")


def one_preset(values, options, scope="process", **fields):
    """A file holding one preset 'P' with the given values."""
    preset = {"values": values}
    preset.update(fields)
    return support.opc_bytes("BBL", {scope: {"P": preset}}, options)


class ValueDecodingTests(unittest.TestCase):
    """Every option type comes back as the profile JSON's text."""

    def decode(self, kind, value):
        data = one_preset({"k": value}, {"k": kind})
        return orca_opc.parse(data)["presets"]["process"]["P"]["k"]

    def test_scalars(self):
        self.assertEqual(self.decode(OPC_FLOAT, 0.2), "0.2")
        self.assertEqual(self.decode(OPC_FLOAT, 6000.0), "6000")
        self.assertEqual(self.decode(OPC_FLOAT, -1.5), "-1.5")
        self.assertEqual(self.decode(OPC_INT, 3), "3")
        self.assertEqual(self.decode(OPC_STRING, "G28\nM104"), "G28\nM104")
        self.assertEqual(self.decode(OPC_PERCENT, 15.0), "15%")
        self.assertEqual(self.decode(OPC_FLOAT_OR_PERCENT, (50.0, True)),
                         "50%")
        self.assertEqual(self.decode(OPC_FLOAT_OR_PERCENT, (0.45, False)),
                         "0.45")
        self.assertEqual(self.decode(OPC_BOOL, True), "1")
        self.assertEqual(self.decode(OPC_BOOL, False), "0")
        self.assertEqual(self.decode(OPC_ENUM, "gyroid"), "gyroid")

    def test_a_single_point_uses_a_comma_and_a_list_of_points_x(self):
        self.assertEqual(self.decode(OPC_POINT, (0.5, 0.5)), "0.5,0.5")
        self.assertEqual(self.decode(OPC_POINT3, (1.0, 2.0, 3.5)),
                         "1,2,3.5")
        self.assertEqual(
            self.decode(OPC_VECTOR | OPC_POINT, [(0, 0), (180, 0)]),
            ["0x0", "180x0"])

    def test_lists(self):
        self.assertEqual(self.decode(OPC_VECTOR | OPC_FLOAT, [0.4, 0.6]),
                         ["0.4", "0.6"])
        self.assertEqual(self.decode(OPC_VECTOR | OPC_INT, [220, 230]),
                         ["220", "230"])
        self.assertEqual(self.decode(OPC_VECTOR | OPC_STRING, ["a", "b"]),
                         ["a", "b"])
        self.assertEqual(self.decode(OPC_VECTOR | OPC_PERCENT, [10.0]),
                         ["10%"])
        self.assertEqual(
            self.decode(OPC_VECTOR | OPC_FLOAT_OR_PERCENT,
                        [(1.0, False), (20.0, True)]), ["1", "20%"])
        self.assertEqual(self.decode(OPC_VECTOR | OPC_BOOL, [True, False]),
                         ["1", "0"])
        self.assertEqual(
            self.decode(OPC_VECTOR | OPC_ENUM, ["Slope Lift", "Auto Lift"]),
            ["Slope Lift", "Auto Lift"])
        self.assertEqual(self.decode(OPC_VECTOR | OPC_STRING, []), [])

    def test_a_nullable_lists_empty_slots_read_nil(self):
        # The enum case was a real failure: Orca 2.5.4's filament
        # presets hold filament_z_hop_types = [nil], and a raw
        # 2147483647 made the engine fall back to "Slope Lift".
        self.assertEqual(self.decode(OPC_VECTOR | OPC_ENUM, [OPC_NIL]),
                         ["nil"])
        self.assertEqual(self.decode(OPC_VECTOR | OPC_FLOAT, [OPC_NIL, 1.0]),
                         ["nil", "1"])
        self.assertEqual(self.decode(OPC_VECTOR | OPC_INT, [OPC_NIL]),
                         ["nil"])
        self.assertEqual(self.decode(OPC_VECTOR | OPC_BOOL, [OPC_NIL]),
                         ["nil"])
        self.assertEqual(
            self.decode(OPC_VECTOR | OPC_FLOAT_OR_PERCENT, [OPC_NIL]),
            ["nil"])

    def test_an_unnamed_enum_value_reads_as_its_number(self):
        self.assertEqual(self.decode(OPC_VECTOR | OPC_ENUM, [7]), ["7"])

    def test_preset_bookkeeping(self):
        data = one_preset(
            {"layer_height": 0.2}, {"layer_height": OPC_FLOAT},
            inherits="fdm_process_common", includes=["a", "b"],
            instantiation="false", description="d", setting_id="GP004",
            renamed_from=["Old name"])
        preset = orca_opc.parse(data)["presets"]["process"]["P"]
        self.assertEqual(preset["name"], "P")
        self.assertEqual(preset["type"], "process")
        self.assertEqual(preset["inherits"], "fdm_process_common")
        self.assertEqual(preset["includes"], ["a", "b"])
        self.assertEqual(preset["instantiation"], "false")
        self.assertEqual(preset["setting_id"], "GP004")
        self.assertEqual(preset["renamed_from"], ["Old name"])
        self.assertEqual(preset["sub_path"], "process/P.json")

    def test_vendor_stamp_and_models(self):
        data = support.opc_bytes("BBL", {}, {}, version="2.8.0.16",
                                 models=["Bambu Lab A1 mini"])
        lib = orca_opc.parse(data, expected_vendor="BBL")
        self.assertEqual((lib["vendor"], lib["version"]), ("BBL", "2.8.0.16"))
        self.assertEqual(lib["models"], ["Bambu Lab A1 mini"])
        self.assertEqual(lib["presets"],
                         {"process": {}, "filament": {}, "machine": {}})


class RefusalTests(unittest.TestCase):
    """Anything but an intact version-2 file is refused, never misread."""

    def setUp(self):
        self.good = one_preset({"k": 1.0}, {"k": OPC_FLOAT})

    def refused(self, data, words):
        with self.assertRaises(orca_opc.OpcError) as ctx:
            orca_opc.parse(data)
        self.assertIn(words, str(ctx.exception))

    def test_the_good_file_reads(self):
        self.assertIn("P", orca_opc.parse(self.good)["presets"]["process"])

    def test_not_a_preset_file(self):
        self.refused(b"PK\x03\x04" + self.good[4:], "not an OrcaSlicer")
        self.refused(b"", "not an OrcaSlicer")

    def test_another_format_version(self):
        data = support.opc_bytes("BBL", {}, {}, format_version=3)
        self.refused(data, "format version 3")

    def test_a_damaged_body(self):
        data = bytearray(self.good)
        data[-12] ^= 0xFF
        self.refused(bytes(data), "checksum")

    def test_a_truncated_or_padded_file(self):
        self.refused(self.good[:-1], "length")
        self.refused(self.good + b"\0", "length")

    def test_a_file_for_another_vendor(self):
        with self.assertRaises(orca_opc.OpcError):
            orca_opc.parse(self.good, expected_vendor="Custom")

class Orca25ProfilesTests(unittest.TestCase):
    """The preset library over a fake 2.5 install."""

    def setUp(self):
        self.sandbox = support.make_sandbox()
        self.addCleanup(shutil.rmtree, self.sandbox, ignore_errors=True)
        self.exe = support.make_fake_orca25(self.sandbox)
        patcher = mock.patch.dict(
            os.environ, {"APPDATA": str(self.sandbox / "AppData")})
        patcher.start()
        self.addCleanup(patcher.stop)

    def system(self):
        return self.sandbox / "AppData" / "OrcaSlicer" / "system"

    def test_the_copy_orcaslicer_updates_is_read_first(self):
        import zlib
        shipped = (self.exe.parent / "resources" / "profiles" / "BBL.opc")
        self.assertTrue(shipped.is_file())
        data = shipped.read_bytes().replace(b"G28 ; A1 mini",
                                            b"G29 ; A1 mini")
        body = data[orca_opc.HEADER_SIZE:]
        head = data[:orca_opc.HEADER_SIZE - 4]
        (self.system() / "BBL.opc").write_bytes(
            head + zlib.crc32(body).to_bytes(4, "little") + body)
        self.assertEqual(orca_presets.resolve_preset(
            self.exe, "machine", A1M)["machine_start_gcode"],
            "G29 ; A1 mini")

    def test_the_install_copy_serves_before_orca_first_starts(self):
        shutil.rmtree(self.system())
        self.assertIn(A1M, orca_presets.list_presets(self.exe, "machine"))
        self.assertEqual(orca_presets.resolve_preset(
            self.exe, "filament", "Bambu PLA Basic @BBL A1M")[
                "filament_type"], ["PLA"])

    def test_layers_apply_parent_then_includes_then_own_values(self):
        merged = orca_presets.resolve_preset(self.exe, "machine", A1M)
        self.assertEqual(merged["printable_height"], "180")   # own wins
        self.assertEqual(merged["nozzle_diameter"], ["0.4"])  # inherited
        self.assertEqual(merged["machine_start_gcode"], "G28 ; A1 mini")
        for meta in ("inherits", "includes", "printer_model", "name"):
            self.assertNotIn(meta, merged)

    def test_the_a1_minis_presets_are_not_the_a1s(self):
        # "@BBL A1" is also the start of the mini's "@BBL A1M" names.
        self.assertEqual(orca_presets.default_presets(self.exe, A1M),
                         ("0.20mm Standard @BBL A1M",
                          "Bambu PLA Basic @BBL A1M"))
        self.assertEqual(
            orca_presets.fitting_presets(self.exe, "process", A1),
            ["0.20mm Standard @BBL A1"])

    def test_lists_resolve_and_scopes(self):
        self.assertEqual(orca_presets.list_presets(self.exe, "machine"), [A1, A1M])
        self.assertIn("Generic PLA @System",
                      orca_presets.list_presets(self.exe, "filament"))
        machine = orca_presets.resolve_preset(self.exe, "machine", A1M)
        self.assertEqual(machine["printable_area"][2], "180x180")
        self.assertEqual(orca_presets.scope_of(self.exe, "nozzle_temperature"),
                         "filament")
        self.assertEqual(orca_presets.scope_of(self.exe, "printable_area"),
                         "machine")
        # Unknown to the library: the prefix fallback still answers.
        self.assertEqual(orca_presets.scope_of(self.exe, "filament_new_key"),
                         "filament")

    def test_a_user_preset_builds_on_the_packed_library(self):
        self.assertIn("My A1 mini draft", orca_presets.list_user_presets("process"))
        merged = orca_presets.resolve_preset(self.exe, "process",
                                       "My A1 mini draft")
        self.assertEqual(merged["wall_loops"], "5")
        self.assertEqual(merged["layer_height"], "0.2")

    def test_a_missing_preset_says_so(self):
        with self.assertRaises(orca_presets.ProfileError) as ctx:
            orca_presets.resolve_preset(self.exe, "machine", "No such printer")
        self.assertIn("No such printer", str(ctx.exception))

    def test_a_damaged_file_is_a_plain_error(self):
        system = self.sandbox / "AppData" / "OrcaSlicer" / "system"
        data = bytearray((system / "BBL.opc").read_bytes())
        data[40] ^= 0xFF
        (system / "BBL.opc").write_bytes(bytes(data))
        with self.assertRaises(orca_presets.ProfileError) as ctx:
            orca_presets.resolve_preset(self.exe, "machine", A1M)
        self.assertIn("checksum", str(ctx.exception))
        self.assertEqual(orca_presets.list_presets(self.exe, "machine"), [])

    def test_preset_meta_follows_the_chain(self):
        self.assertEqual(orca_presets.preset_meta(self.exe, "machine", A1M), {
            "printer_model": "Bambu Lab A1 mini", "printer_variant": "0.4"})
        self.assertEqual(
            orca_presets.preset_meta(self.exe, "process", "My A1 mini draft"),
            {"compatible_printers": [A1M]})
        self.assertEqual(
            orca_presets.preset_meta(self.exe, "machine", A1M,
                               keys=("default_print_profile",)),
            {"default_print_profile": "0.20mm Standard @BBL A1M"})
        self.assertEqual(orca_presets.preset_meta(self.exe, "machine", "Nope"), {})

    def test_the_builder_writes_printer_model_into_the_machine_preset(self):
        written = {}

        def fake_run(cmd, cwd=None, **kw):
            machine_json = cmd[cmd.index("--load-settings") + 1].split(";")[0]
            written.update(json.loads(Path(machine_json).read_text(
                encoding="utf-8")))
            raise OSError("stop here")

        with mock.patch("build_job.run", fake_run):
            with self.assertRaises(Exception):
                newjob.create_from_presets(
                    self.exe, A1M, [support.TEST_PROJECT],
                    self.sandbox / "out.3mf")
        self.assertEqual(written["printer_model"], "Bambu Lab A1 mini")
        self.assertEqual(written["printer_variant"], "0.4")
        self.assertEqual(written["printable_area"][2], "180x180")


class PresetSwitchBookkeepingTests(unittest.TestCase):
    """Switching presets carries the bookkeeping OrcaSlicer's engine
    checks: a stale print_compatible_printers made it refuse the slice
    ("process not compatible with printer", 2026-12-22)."""

    def setUp(self):
        self.sandbox = support.make_sandbox()
        self.addCleanup(shutil.rmtree, self.sandbox, ignore_errors=True)
        self.exe = support.make_fake_orca25(self.sandbox)
        patcher = mock.patch.dict(
            os.environ, {"APPDATA": str(self.sandbox / "AppData")})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.project = self.sandbox / "orca.3mf"
        shutil.copy2(ORCA_SPECIMEN, self.project)

    def session(self):
        return support.ProjectSession(self.project, slicer_exe=self.exe)

    def saved_settings(self):
        return json.loads(engine.load_entries(self.project)[
            engine.PROJECT_SETTINGS_ENTRY])

    def test_a_process_switch_updates_print_compatible_printers(self):
        before = self.saved_settings()["print_compatible_printers"]
        self.assertEqual(before, ["Bambu Lab X1 Carbon 0.4 nozzle"])
        s = self.session()
        self.assertTrue(s.stage_preset("process", "0.12mm Fine @BBL A1M"))
        s.save()
        after = self.saved_settings()
        self.assertEqual(after["print_settings_id"], "0.12mm Fine @BBL A1M")
        self.assertEqual(after["print_compatible_printers"], [A1M])
        self.assertEqual(after["layer_height"], "0.12")

    def test_a_printer_switch_updates_printer_model(self):
        s = self.session()
        self.assertTrue(s.stage_preset("machine", A1M))
        s.save()
        after = self.saved_settings()
        self.assertEqual(after["printer_settings_id"], A1M)
        self.assertEqual(after["printer_model"], "Bambu Lab A1 mini")
        self.assertEqual(after["printable_area"][2], "180x180")
        # The project has no printer_variant key: none is invented.
        self.assertNotIn("printer_variant", after)

@unittest.skipUnless(REAL_BBL_OPC.is_file(),
                     "OrcaSlicer 2.5 is not installed on this machine")
class RealOrca25LibraryTests(unittest.TestCase):
    """The BBL.opc OrcaSlicer installed here, read straight from disk."""

    def test_the_whole_file_reads_and_its_presets_resolve(self):
        lib = orca_opc.parse(REAL_BBL_OPC.read_bytes(), "BBL")
        self.assertEqual(lib["vendor"], "BBL")
        self.assertGreater(len(lib["presets"]["machine"]), 50)
        exe = support.real_orca_exe()
        machine = orca_presets.resolve_preset(exe, "machine", A1M)
        self.assertEqual(machine["printable_area"],
                         ["0x0", "180x0", "180x180", "0x180"])
        self.assertTrue(machine["machine_start_gcode"])

    def test_no_raw_nil_numbers_leak_through(self):
        lib = orca_opc.parse(REAL_BBL_OPC.read_bytes(), "BBL")
        for table in lib["presets"].values():
            for preset in table.values():
                for key, value in preset.items():
                    for v in value if isinstance(value, list) else [value]:
                        self.assertNotEqual(v, "2147483647", key)


if __name__ == "__main__":
    unittest.main()
