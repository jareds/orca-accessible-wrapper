"""The test runner GitHub uses (scripts/run_tests.py): what it counts, and
when a skipped test fails the run."""

import sys
import unittest

import support

sys.path.insert(0, str(support.REPO_ROOT / "scripts"))
import run_tests  # noqa: E402


def outcome(ran=3, skipped=(), failures=()):
    result = unittest.TestResult()
    result.testsRun = ran
    result.skipped = [(None, reason) for reason in skipped]
    result.failures = [(None, text) for text in failures]
    return result


class ReportTests(unittest.TestCase):
    def test_skips_are_counted_by_reason(self):
        text, passed = run_tests.report(
            outcome(5, ["Windows-only flag"] * 2 + ["no build"]), [])
        self.assertTrue(passed)
        self.assertIn("- Run: 2\n", text)
        self.assertIn("- Skipped: 3\n  - 2: Windows-only flag\n"
                      "  - 1: no build\n", text)

    def test_a_skip_that_must_not_happen_fails_the_run(self):
        result = outcome(skipped=["OrcaSlicer not installed"])
        self.assertTrue(run_tests.report(result, ["cascadio"])[1])
        text, passed = run_tests.report(result, ["orcaslicer"])
        self.assertFalse(passed)
        self.assertIn("must not be skipped here: OrcaSlicer not installed",
                      text)

    def test_failures_and_an_empty_run_do_not_pass(self):
        self.assertFalse(run_tests.report(outcome(failures=["x"]), [])[1])
        self.assertFalse(run_tests.report(outcome(ran=0), [])[1])


if __name__ == "__main__":
    unittest.main()
