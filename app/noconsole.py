"""noconsole.py - keep helper programs' windows off the screen.

Orca-Accessible-Wrapper is built without a console (packaging/Orca-Accessible-Wrapper.spec,
console=False). On Windows a program without a console that starts a
console-subsystem helper, such as powershell, gets a black terminal window opened for the helper,
in front of everything, with the helper's output scrolling in it.
A screen reader may even move to it. OrcaSlicer's own program is a
GUI-subsystem one and never shows one.

Every helper launch passes hidden() so the helper runs without a
window; its output still goes wherever the call sends it.
"""

import subprocess
import sys


def hidden():
    """Popen keyword arguments that keep a console helper windowless.

    Empty off Windows, where no such window exists.
    """
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}
