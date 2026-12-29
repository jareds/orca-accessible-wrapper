"""run_tests.py - the tests as GitHub runs them: skipped tests are counted
and named, and some may not be skipped at all.

    mise run test:ci --must-run OrcaSlicer
    mise run test:ci tests.test_packaged --must-run "packaged build"

Without a module name, the whole suite. --must-run fails the run when a
test was skipped for a reason with that text in it, so a test machine
that lost OrcaSlicer does not pass by testing less. On GitHub the
counts also go on the run's summary page.
"""

import argparse
import os
import sys
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def report(result, must_run):
    """(the summary as Markdown, whether the run counts as passed)."""
    reasons = Counter(reason for _test, reason in result.skipped)
    missing = sorted(r for r in reasons
                     if any(text.lower() in r.lower() for text in must_run))
    passed = (result.wasSuccessful() and result.testsRun > 0
              and not missing)
    lines = [f"## Tests {'passed' if passed else 'failed'}", "",
             f"- Run: {result.testsRun - len(result.skipped)}",
             f"- Failed: {len(result.failures) + len(result.errors) + len(result.unexpectedSuccesses)}",
             f"- Skipped: {len(result.skipped)}"]
    lines += [f"  - {count}: {reason}"
              for reason, count in reasons.most_common()]
    if not result.testsRun:
        lines += ["", "No tests were found."]
    if missing:
        lines += ["", "These tests must not be skipped here: "
                  + "; ".join(missing) + "."]
    return "\n".join(lines) + "\n", passed


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("modules", nargs="*")
    parser.add_argument("--must-run", action="append", default=[],
                        metavar="TEXT")
    args = parser.parse_args()
    loader = unittest.defaultTestLoader
    if args.modules:
        sys.path.insert(0, str(ROOT))
        suite = loader.loadTestsFromNames(args.modules)
    else:
        suite = loader.discover(str(ROOT / "tests"))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    text, passed = report(result, args.must_run)
    print("\n" + text, flush=True)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text + "\n")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
