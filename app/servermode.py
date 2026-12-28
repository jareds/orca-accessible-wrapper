"""servermode.py - Orca-Accessible-Wrapper as a plain server, with no window.

    python app/orca_accessible_wrapper.py --server                    this machine only
    python app/orca_accessible_wrapper.py --server --host 0.0.0.0     the whole network

For running Orca-Accessible-Wrapper on one machine (a virtual machine, a computer
without a screen) and using it from the browser of another. Files stay
on the machine Orca-Accessible-Wrapper runs on, so paths are paths over there, and
the Browse buttons are left out: their dialog would open on the wrong
computer.

There is no login and no encryption. Whoever can reach the port can do
everything the pages can do, which includes choosing the program that
is run as the slicer. That is why the server listens on this machine
only until --host says otherwise. Requests that other websites send
through the user's browser are still refused (server.py, "who is
asking?").
"""

import argparse
import socket

import diagnostics
import filedialog
import server
from version import VERSION

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8462
ANY_HOST = "0.0.0.0"


def parser():
    p = argparse.ArgumentParser(
        prog="orca-accessible-wrapper",
        description="Without options: open Orca-Accessible-Wrapper on this computer.")
    p.add_argument("--server", action="store_true",
                   help="only run the server; open no window or browser")
    p.add_argument("--host", metavar="ADDRESS",
                   help=f"with --server: the address to listen on (default "
                        f"{DEFAULT_HOST}, this machine only; {ANY_HOST} is "
                        "every network this machine is on)")
    p.add_argument("--port", type=int, metavar="NUMBER",
                   help=f"with --server: the port (default {DEFAULT_PORT})")
    p.add_argument("--allow-host", action="append", metavar="NAME",
                   help="with --server: another name browsers use for this "
                        "machine; may be repeated")
    return p


def parse(argv):
    p = parser()
    args = p.parse_args(argv)
    if not args.server and (args.host or args.port is not None
                            or args.allow_host):
        p.error("--host, --port and --allow-host need --server")
    if args.port is not None and not 1 <= args.port <= 65535:
        p.error("--port must be from 1 to 65535")
    return args


def machine_names():
    """The names other machines are likely to know this one by."""
    name = socket.gethostname().lower()
    short = name.partition(".")[0]
    return {n for n in (name, short, f"{short}.local") if n.strip(".")}


def network_address():
    """This machine's address on its main network, or "" without one.

    Connecting a UDP socket sends nothing; it only makes the system pick
    the address it would send from (192.0.2.1 is reserved for examples).
    """
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return ""


def urls(host, port):
    """The addresses to open, for the start-up message."""
    if host != ANY_HOST:
        return [f"http://{host}:{port}/"]
    hosts = [network_address(), socket.gethostname().lower()]
    return [f"http://{h}:{port}/" for h in hosts if h]


def run(host=None, port=None, allow_hosts=()):
    """Serve until Ctrl+C or the process is ended. Returns the exit code."""
    host = host or DEFAULT_HOST
    port = DEFAULT_PORT if port is None else port
    names = machine_names() | {n.strip().lower() for n in allow_hosts or ()}
    try:
        httpd = server.make_server(port, host=host, names=names)
    except OSError as e:
        print(f"Orca-Accessible-Wrapper could not listen on {host} port {port}: "
              f"{e.strerror or e}.\nIs it already running? --port chooses "
              "another port.", flush=True)
        return 1
    filedialog.enabled = False
    print("Orca-Accessible-Wrapper is running. Open one of these in a browser:"
          if host == ANY_HOST else
          "Orca-Accessible-Wrapper is running. Open this in a browser:")
    for url in urls(host, port):
        print(f"  {url}")
    if host not in server.LOCAL_HOSTS:
        print("There is no password: anyone who can reach this address "
              "can use it.")
    print("Press Ctrl+C to stop.", flush=True)
    diagnostics.log(f"Orca-Accessible-Wrapper {VERSION} started as a server on "
                    f"{host} port {port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("Orca-Accessible-Wrapper stopped.")
    finally:
        httpd.server_close()
        diagnostics.log("Orca-Accessible-Wrapper server stopped")
    return 0
