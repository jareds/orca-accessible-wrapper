# Developing on Linux

The program runs from source on Linux in the browser. Its own window
and the installer are Windows only for now.

    mise trust
    mise install
    mise run bootstrap
    mise run dev

`bootstrap` installs the Python packages into `.venv` and unpacks
OrcaSlicer 2.5.4 into `.tools/orca/` (about 200 MB to download).
Both folders are git-ignored. The Settings page finds that OrcaSlicer
by itself. Slicing needs no display.

Settings and the diagnostics log are in
`~/.config/orca-accessible-wrapper/`.

## Using it from another machine

    mise run serve

runs Orca-Accessible-Wrapper as a server without opening a browser, listening on
port 8462 on every network the machine is on, and prints the addresses
to open. Options go after the task name, for example
`mise run serve --port 9000`. `python app/orca_accessible_wrapper.py --server`
without `--host` listens on the machine itself only.

- Files stay on the machine running Orca-Accessible-Wrapper: type paths as they
  are there. There are no Browse buttons in this mode.
- There is no password and no encryption. Anyone who can reach the port
  can use every page, including the setting for which program runs as
  the slicer. Use it only on a network you trust.
- The server answers to its IP addresses and its own host name. For any
  other name, such as a full Tailscale name, add `--allow-host NAME`.
- The firewall has to let the port in. On NixOS:
  `networking.firewall.allowedTCPPorts = [ 8462 ];`

## System libraries

OrcaSlicer is a desktop program, so it needs GTK 3, WebKitGTK 4.1,
libsecret and OpenGL's libraries even when it only slices from the
command line. `mise run setup:orca` starts it and lists every library
that is missing.

### NixOS

Enable nix-ld and give it these packages, then rebuild and log in
again:

```nix
programs.nix-ld.enable = true;
programs.nix-ld.libraries = with pkgs; [
  at-spi2-core cairo dbus fontconfig gdk-pixbuf glib
  gst_all_1.gst-plugins-base gst_all_1.gstreamer
  gtk3 harfbuzz libdrm libglvnd libice libsecret libsm libsoup_3
  libx11 libxext libxkbcommon pango wayland webkitgtk_4_1
];
```

### Debian and Ubuntu

Not tried yet; these packages should bring everything:

    sudo apt install libgtk-3-0t64 libwebkit2gtk-4.1-0 libsecret-1-0 \
        libgl1 libegl1 libopengl0 libgstreamer-plugins-base1.0-0

## Printers

Until OrcaSlicer's own window has been started once, its config folder
(`~/.config/OrcaSlicer/system`) does not exist and only Bambu Lab's
printers are offered.

## Tests

    mise run test

Four tests of Creality Print's command line (`TestCreality73Engine`)
fail on Linux: they need its Windows program name. Tests that need a
slicer which is not installed are skipped.
