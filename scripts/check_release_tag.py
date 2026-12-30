"""check_release_tag.py - stop a release whose tag is not the version.

    python scripts/check_release_tag.py v0.1.0

The program, its installer and its file properties take the version from
app/version.py. Without this check a tag could promise another one.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from version import VERSION  # noqa: E402


def problem(tag, version=VERSION):
    """What is wrong with the tag, or ""."""
    if tag == f"v{version}":
        return ""
    return (f"The tag is {tag}, but app/version.py says {version}. Change "
            f"the version on main first, or use the tag v{version}.")


def main(argv):
    if len(argv) != 1:
        raise SystemExit(__doc__)
    if problem(argv[0]):
        raise SystemExit(problem(argv[0]))
    print(f"{argv[0]} matches app/version.py.")


if __name__ == "__main__":
    main(sys.argv[1:])
