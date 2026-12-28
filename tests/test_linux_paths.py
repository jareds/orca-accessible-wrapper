"""Where OrcaSlicer and its presets are found on Linux."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import support  # noqa: F401 (puts app/ on the path)
import backends
import profiles


class TestShippedProfiles(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def check(self, exe, where):
        (self.root / where).mkdir(parents=True)
        self.assertEqual(self.root / where,
                         profiles.shipped_profiles(str(self.root / exe)))

    def test_beside_the_program(self):
        self.check("orca-slicer", "resources/profiles")

    def test_program_in_bin(self):
        self.check("bin/orca-slicer", "resources/profiles")

    def test_linux_package(self):
        self.check("bin/orca-slicer", "share/OrcaSlicer/profiles")

    def test_no_program(self):
        self.assertIsNone(profiles.shipped_profiles(None))


@unittest.skipIf(sys.platform == "win32", "Linux only")
class TestConfigFolder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.flavour = backends.get_backend("orca").flavour

    def root(self, **env):
        with mock.patch.dict(os.environ, env):
            os.environ.pop("APPDATA", None)
            if "XDG_CONFIG_HOME" not in env:
                os.environ.pop("XDG_CONFIG_HOME", None)
            return self.flavour.appdata_root()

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
