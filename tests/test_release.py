"""Publishing on GitHub: the tag check, and rules for every workflow."""

import re
import sys
import unittest

import support

sys.path.insert(0, str(support.REPO_ROOT / "scripts"))
import check_release_tag  # noqa: E402
from version import VERSION  # noqa: E402

WORKFLOWS = {p.name: p.read_text(encoding="utf-8") for p in sorted(
    (support.REPO_ROOT / ".github" / "workflows").glob("*.yml"))}


class TagTests(unittest.TestCase):
    def test_only_the_programs_own_version_passes(self):
        self.assertEqual(check_release_tag.problem("v" + VERSION), "")
        for tag in (VERSION, "v" + VERSION + ".1", "v1.4.1", "", "main"):
            with self.subTest(tag=tag):
                self.assertIn("app/version.py says",
                              check_release_tag.problem(tag))


class WorkflowTests(unittest.TestCase):
    def test_actions_are_pinned_to_a_commit(self):
        for name, text in WORKFLOWS.items():
            for action in re.findall(r"uses: (\S+)", text):
                if not action.startswith("./"):
                    self.assertRegex(action, r"@[0-9a-f]{40}$", name)

    def test_a_strangers_pull_request_gets_no_rights(self):
        for name, text in WORKFLOWS.items():
            code = re.sub(r"#.*", "", text)
            self.assertNotIn("pull_request_target", code, name)
            self.assertIn("\npermissions:\n  contents: read\n", code, name)
            if "pull_request:" in code:
                self.assertNotIn(": write", code, name)
                self.assertNotIn("secrets.", code, name)


if __name__ == "__main__":
    unittest.main()
