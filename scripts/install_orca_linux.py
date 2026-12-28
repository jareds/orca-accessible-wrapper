"""install_orca_linux.py - put OrcaSlicer into .tools/ for development.

    mise run setup:orca

Downloads the pinned OrcaSlicer AppImage, checks its SHA-256, unpacks
it (so no FUSE is needed) and writes a small launcher beside its
resources folder:

    .tools/orca/<version>/squashfs-root/orca-slicer

The AppImage's own AppRun is not used: it wants /bin/bash and looks
for libraries only in the standard folders, which NixOS does not have.
The launcher runs the program itself with the libraries the AppImage
brings; the rest (GTK 3, WebKitGTK 4.1, libsecret, OpenGL...) comes
from the system, even for slicing from the command line. The last step
runs the program and names whatever is still missing.
"""

import hashlib
import platform
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

VERSION = "2.5.4"
BASE = ("https://github.com/OrcaSlicer/OrcaSlicer/releases/download/"
        f"v{VERSION}/")
# machine -> (file name, SHA-256 as GitHub publishes it)
FILES = {
    "x86_64": (
        f"OrcaSlicer_Linux_AppImage_Ubuntu2404_V{VERSION}.AppImage",
        "aea86c5739040cec064a9e39b60ed3ac2eaa9e8955d2f5a72a2dc021cb91f594"),
    "aarch64": (
        f"OrcaSlicer_Linux_AppImage_Ubuntu2404_aarch64_V{VERSION}.AppImage",
        "e776090e702561546c2efb37f87de89622e966005c461285238417a09b072ec1"),
}
ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / ".tools" / "orca" / VERSION

LAUNCHER = """#!/bin/sh
# Written by scripts/install_orca_linux.py.
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
export LC_ALL=C
libs="$here/lib/orca-runtime"
export LD_LIBRARY_PATH="$libs${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
exec "$here/bin/orca-slicer" "$@"
"""


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def download(name, digest):
    image = TARGET / name
    if image.is_file() and sha256(image) == digest:
        return image
    print(f"Downloading {name} (about 200 MB)")
    part = image.with_suffix(".part")
    with urllib.request.urlopen(BASE + name, timeout=60) as src, \
            open(part, "wb") as dst:
        shutil.copyfileobj(src, dst, 1024 * 1024)
    found = sha256(part)
    if found != digest:
        part.unlink()
        raise SystemExit(f"The download's SHA-256 is {found}, not the "
                         f"expected {digest}. Nothing was installed.")
    part.replace(image)
    return image


def missing_libraries(program):
    """Library names the launcher's program cannot find, by ldd."""
    libs = program.parent.parent / "lib" / "orca-runtime"
    script = ('export LD_LIBRARY_PATH="$1${LD_LIBRARY_PATH:+:'
              '$LD_LIBRARY_PATH}${NIX_LD_LIBRARY_PATH:+:'
              '$NIX_LD_LIBRARY_PATH}"; ldd "$2"')
    try:
        out = subprocess.run(["sh", "-c", script, "sh", libs, program],
                             capture_output=True, text=True).stdout
    except OSError:
        return []
    return sorted(set(re.findall(r"^\s*(\S+) => not found", out, re.M)))


def main():
    if sys.platform != "linux":
        raise SystemExit("This is for Linux; on Windows use "
                         "mise run setup:orca-windows.")
    machine = platform.machine()
    if machine not in FILES:
        raise SystemExit(f"OrcaSlicer has no Linux build for {machine}.")
    TARGET.mkdir(parents=True, exist_ok=True)
    root = TARGET / "squashfs-root"
    if not (root / "bin" / "orca-slicer").is_file():
        image = download(*FILES[machine])
        image.chmod(0o755)
        print("Unpacking")
        subprocess.run([str(image), "--appimage-extract"], cwd=TARGET,
                       stdout=subprocess.DEVNULL, check=True)
    launcher = root / "orca-slicer"
    launcher.write_text(LAUNCHER, encoding="utf-8")
    launcher.chmod(0o755)

    # In TARGET: even --help leaves a result.json where it runs.
    run = subprocess.run([str(launcher), "--help"], cwd=TARGET,
                         capture_output=True, text=True)
    if run.returncode == 0 and "OrcaSlicer" in run.stdout:
        print(f"OrcaSlicer {VERSION} runs: {launcher}")
        return 0
    print(f"OrcaSlicer {VERSION} is unpacked but does not start:")
    print("  " + (run.stderr or run.stdout).strip()[:400])
    missing = missing_libraries(root / "bin" / "orca-slicer")
    if missing:
        print("Libraries this system does not provide:")
        for name in missing:
            print("  " + name)
        print("See docs/linux-development.md for the packages to install.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
