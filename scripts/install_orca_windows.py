"""install_orca_windows.py - unpack OrcaSlicer on Windows without winget.

    mise run setup:orca-portable

For GitHub's test machines, where winget may not work. Downloads the
portable build of the version pinned in install_orca_linux.py, checks
its SHA-256 and unpacks it where OrcaSlicer's own installer puts it, so
the program and the tests find it by themselves. That folder needs an
elevated terminal. An OrcaSlicer that is already there is left alone.
"""

import os
import sys
import zipfile
from pathlib import Path

from install_orca_linux import TARGET, VERSION, download

NAME = f"OrcaSlicer_Windows_V{VERSION}_x64_portable.zip"
# As GitHub publishes it. Change it together with VERSION.
SHA256 = "8378dc73f1915dd7bb7dae8fcb6c660e6e8aa875e47cdc4ba5340d344bebcf2d"


def main():
    if sys.platform != "win32":
        raise SystemExit("This is for Windows; on Linux use "
                         "mise run setup:orca.")
    folder = Path(os.environ.get("ProgramFiles", r"C:\Program Files"),
                  "OrcaSlicer")
    if folder.exists():
        print(f"{folder} already exists; nothing was changed.")
        return 0
    TARGET.mkdir(parents=True, exist_ok=True)
    archive = download(NAME, SHA256)
    print("Unpacking")
    with zipfile.ZipFile(archive) as z:
        z.extractall(folder)
    if not (folder / "orca-slicer.exe").is_file():
        raise SystemExit(f"orca-slicer.exe is not in {folder}.")
    print(f"OrcaSlicer {VERSION} is in {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
