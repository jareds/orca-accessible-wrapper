"""OrcaSlicer's program: its settings folder and its version stamps."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import support  # noqa: F401 (puts app/ on the path)
import orca_program


class VersionTests(unittest.TestCase):

    def test_series(self):
        self.assertEqual(orca_program.series("OrcaSlicer-2.5.4"), "2.5")
        for other in ("BambuStudio-02.08.02.61", "", None,
                      "(unknown application)", "OrcaSlicer-dev"):
            self.assertEqual(orca_program.series(other), "", other)

    def test_verified_and_unknown_versions_are_quiet(self):
        for quiet in ("OrcaSlicer-2.4.2", "OrcaSlicer-2.5.4",
                      "BambuStudio-02.08.02.61", ""):
            self.assertIsNone(orca_program.unverified_note(quiet, "x"))

    def test_an_unverified_version_is_a_caution_not_a_refusal(self):
        note = orca_program.unverified_note("OrcaSlicer-2.6.0",
                                            "This project")
        self.assertIn("This project", note)
        self.assertIn("2.6", note)
        self.assertIn("checked structurally", note,
                      "the caution must say the safety net still holds")


@unittest.skipIf(sys.platform == "win32", "Linux only")
class ConfigFolderTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)

    def root(self, **env):
        with mock.patch.dict(os.environ, env):
            os.environ.pop("APPDATA", None)
            if "XDG_CONFIG_HOME" not in env:
                os.environ.pop("XDG_CONFIG_HOME", None)
            return orca_program.config_folder()

    def test_dot_config(self):
        folder = self.home / ".config" / "OrcaSlicer"
        folder.mkdir(parents=True)
        self.assertEqual(folder, self.root(HOME=str(self.home)))

    def test_xdg_config_home(self):
        folder = self.home / "xdg" / "OrcaSlicer"
        folder.mkdir(parents=True)
        self.assertEqual(folder, self.root(
            HOME=str(self.home), XDG_CONFIG_HOME=str(self.home / "xdg")))

    def test_never_started(self):
        self.assertIsNone(self.root(HOME=str(self.home)))


if __name__ == "__main__":
    unittest.main()
