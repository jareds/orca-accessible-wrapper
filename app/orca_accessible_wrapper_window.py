"""orca_accessible_wrapper_window.py - the packaged program's entry point.

Orca-Accessible-Wrapper.exe runs this: the server starts, the Orca-Accessible-Wrapper window
opens, and everything stops when the window closes (appwindow.py).
Developers keep using orca_accessible_wrapper.py, which opens a browser tab and
prints to a console instead. Orca-Accessible-Wrapper-Server.exe is this
too, with a console and always in server mode.

    python app\\orca_accessible_wrapper_window.py            the window, as installed
    python app\\orca_accessible_wrapper_window.py --serve 8470   server only (tests)
    python app\\orca_accessible_wrapper_window.py --server       server mode (servermode.py)
"""

import sys

import appwindow

if __name__ == "__main__":
    sys.exit(appwindow.main())
