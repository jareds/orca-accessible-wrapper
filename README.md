# Orca-Accessible-Wrapper

**Make G-code with OrcaSlicer using a screen reader.** Built for blind
and low-vision makers, and friendly for everyone.

Orca-Accessible-Wrapper takes a model file to a finished G-code file through
ordinary pages: every setting is a labelled field and every result is
given in words. OrcaSlicer does the slicing. You download the G-code, or
send it to [Bambuddy](https://github.com/maziggy/bambuddy) if you use that
to run your printers. This program never talks to a printer itself.

It is a fork of
[AccessSlice](https://github.com/Accessible3D-Edis/AccessSlice) by Edis
Adilovic, developed separately since December 2026. AccessSlice works with
several slicers and can send prints to printers. This fork does neither.

**This is an early version.** Installers for Windows are on the
[releases page](https://github.com/jareds/orca-accessible-wrapper/releases);
if there is none yet, set the program up from its source code. The
installers are not signed, so Windows may warn you about them. The window
and the installer have not been tried by hand on Windows since the fork.
G-code from this fork has been printed on one printer so far, a Bambu Lab
A1 mini, and that worked. For any other printer, check the first file in
another program before you print it. What is still to do is in the
[GitHub issues](https://github.com/jareds/orca-accessible-wrapper/issues).

## Contents

- What it does
- Which printers work
- Getting started on Windows
- Getting started on Linux
- Using it from another computer
- The first start
- A print job, step by step
- Moving around with a screen reader
- Privacy and safety
- When something goes wrong
- Reporting a problem
- How AI is used
- For developers
- Licence

## What it does

OrcaSlicer draws its own screens, and screen readers cannot use most of
them. Orca-Accessible-Wrapper replaces the screens and keeps the slicer:

- A slicer project (a 3MF file) is a zip of mostly plain text.
  Orca-Accessible-Wrapper shows its settings - layer height, walls, infill,
  supports, filaments, where each object sits on the plate - as pages with
  real headings, labelled fields and buttons.
- It slices with OrcaSlicer's own engine and OrcaSlicer's own printer and
  filament profiles.
- It gives the result in words: print time, filament used and any
  warnings. A preview describes the print layer by layer.
- It gives you the G-code as a download, or sends it to Bambuddy.

The 3D view of the plate and the picture of the sliced print are there for
sighted helpers. Every fact in them is also on the page in words.

## Which printers work

You choose from the list of every printer your OrcaSlicer supports. In
December 2026 we built and sliced a small cube for 212 of them with
OrcaSlicer 2.5.4, and 200 worked. That shows that G-code comes out, not
that it has been printed.

Known problems:

- **Bambu Lab H2C, H2D, H2D Pro and X2D** (two nozzles): OrcaSlicer
  crashes or hangs when it slices a new project for them.
- **A few printers of other makers**: OrcaSlicer refuses its own profiles
  for them when it is run without its screens. The page then shows
  OrcaSlicer's own reason.
- **Projects saved by a newer Bambu Studio** may be refused by OrcaSlicer.

## Getting started on Windows

You need Windows 10 or 11, 64-bit. If the
[releases page](https://github.com/jareds/orca-accessible-wrapper/releases)
has an installer, download and run it, and install OrcaSlicer 2.5.4 too.

To run the program from its source code takes a few commands in a
terminal:

1. Install [mise](https://mise.jdx.dev), which fetches everything else.
2. Download this project's source code and open a terminal **as
   administrator** in its folder.
3. Run these, one after the other:

       mise trust
       mise install
       mise run bootstrap

   This installs Python and the packages the program needs, and, with
   winget, OrcaSlicer and Inno Setup (used only to build the installer).
4. Start the program, from an ordinary terminal from now on:

       mise run window

`mise run dev` opens it in your browser instead of its own window. To make
an installer, see "Building the installer" below.

It can be installed next to AccessSlice and shares no settings with it.

## Getting started on Linux

On Linux the program runs in your browser; it has no window of its own
yet. With [mise](https://mise.jdx.dev) installed, in the project's folder:

    mise trust
    mise install
    mise run bootstrap
    mise run dev

`bootstrap` also downloads OrcaSlicer (about 200 MB). OrcaSlicer needs
some system libraries, which
[docs/linux-development.md](docs/linux-development.md) lists.

## Using it from another computer

    mise run serve

runs the program as a server and prints the addresses to open in a browser
on any computer in your network. An installed copy has
`Orca-Accessible-Wrapper-Server.exe` for this; start it with
`--host 0.0.0.0`, or only the computer it runs on can open it.

**There is no password and no encryption.** Anyone who can reach the
address can use every page, so do this only on a network you trust.

You can upload model files and projects from the computer you are
browsing from, and the G-code downloads to it. An uploaded project is
copied into the projects folder on the server, and that copy is the one
you edit. Files that are on the server already can be opened by typing
their path there. One upload can be up to 2 GB. Ports, host names and
firewalls are covered in
[docs/linux-development.md](docs/linux-development.md).

## The first start

1. **Where is OrcaSlicer, and where should projects live?** The program
   looks for OrcaSlicer and suggests a folder in your Documents. Versions
   2.4 and 2.5 are tested; with another version you are told so.
2. **Choose your printer.** Pick a manufacturer or type part of the name,
   such as "a1 mini", then choose the printer with the nozzle size that is
   fitted. You can add several printers.
3. **The tour** explains every page and tab. You can skip it and come back
   through **Help and tour**.

You do not need to set anything up in OrcaSlicer first. Your answers can
be changed later under **Settings** and **Printers**.

If you use Bambuddy, **Settings** also leads to a page for its address and
API key, with a button that tests the connection. The API key needs Read
Status, Manage Library and Manage Queue. It was made for Bambuddy 1.3.1.

## A print job, step by step

1. **Start a new print job** on the Home page. Give the project a name,
   which is also its file name, and choose the printer, then
   one or more STL, STEP or OBJ files with the file button, or type the
   full path of one. Several files go into one project.
   Orca-Accessible-Wrapper builds the project and opens it. It starts with
   OrcaSlicer's defaults for the printer, or with settings you saved: in
   an open project, go to **Printer and presets** and choose **Save these
   settings under a name**. Your saved settings are then listed with the
   printers, and each choice says which filament and build plate it gives.
   The same tab uses them in a project that is open already.
   A large model can take a while, and the page keeps telling you the time.

   Or **Open a project file** you saved earlier.

2. **Edit** on the tabs: Quality, Strength, Support, Speed, Adhesion,
   Multimaterial, Others, Filaments, Printer and presets, Placement, Pauses and filament
   changes, All settings and Backups. Each tab starts with the settings
   that matter most, in plain language. Changes are staged first; the
   Review page lists old and new values, and **Save** writes them all and
   keeps a backup.

   - **Placement** can orient an object by itself or put a side you choose
     face down. It also arranges the plate, makes copies and adds models.
   - **Pauses and filament changes** pauses the print at a height, to put
     in a magnet or a nut, or changes the filament there. **Find the
     heights where an opening gets covered** lists where a hidden pocket
     gets its roof.

3. **Slice now** on the Slice page. Warnings come first. The report then
   gives the print time and the filament used, and **Preview** describes
   the layers. With several plates you can slice all of them or one.

4. **Download the G-code** from the report. The same print is also offered
   as a .gcode.3mf file. Take it to the printer the way you like: a memory
   card, a USB drive or the printer's own software.

   Or **Send to Bambuddy**, if you entered its address under **Settings**.
   A page first says what will be sent and what is loaded in each AMS slot.
   It suggests a slot for each filament, and you can choose another. Then
   **Send and print** starts the print when the printer is ready, and
   **Send and wait in the queue** leaves the start to you, in Bambuddy. A
   file for another printer model, or one from before your last save, is
   not sent.

5. **Before you print**, check that the build plate is empty and that the
   printer and nozzle on the **Printer and presets** tab are yours.

## Moving around with a screen reader

- **Landmarks.** Every page has a banner with the top navigation
  (Home, Open a project, Settings, Help and tour, Diagnostics) and a
  main region. Editor pages add a navigation named "Project sections"
  for the tabs.
- **Headings.** One heading level 1 per page; sections are level 2,
  setting groups level 3. The heading key is the fastest way through
  a long tab.
- **Results.** After every button, the result is spoken and shown in
  a status line near the top. Focus stays on the control you pressed,
  so you never land back at the top of the page.
- **Fields.** Every field has a label, a unit where one applies, and
  a help text. Values stay exactly as OrcaSlicer stores them.
- **Questions.** Where the slicer would show a dialog (millimetres or
  percent), Orca-Accessible-Wrapper asks the same question as a page with Yes
  and No.
- **Zoom and themes.** Pages reflow up to 400% zoom without sideways
  scrolling, and follow Windows' light or dark setting.

**Help and tour** in the top navigation explains every page and tab,
and can be read at any time.

## Privacy and safety

- **Your models and projects stay on your computer**, unless you send a
  print to Bambuddy. The program contacts
  no website and no printer, checks for no updates and sends no usage
  reports. Setting it up from source does download its parts.
- **Bambuddy is the one exception, and only if you set it up.**
  [Bambuddy](https://github.com/maziggy/bambuddy) is a separate program
  that runs printers. If you enter its address under **Settings**, this
  program contacts that address, and only when you press a button for it.
  A sliced file is sent only when you press one of the two send buttons,
  and the sliced file contains the models. The API
  key is stored in this program's settings file, is never shown again and
  is not written to the log. With an address that begins with http, it
  crosses your network unencrypted.
- **Only this computer can open it**, unless you start it as a server for
  your network. Requests from other websites open in your browser are
  refused either way.
- **Your files are safe.** Every save keeps a backup (the last ten are on
  the Backups tab, each restorable with one button) and checks the new
  file before saying it was saved. If a check fails, the original is put
  back untouched.

## When something goes wrong

- **Diagnostics**, in the top navigation, lists what the program did, in
  order, with the details of any unexpected error.
- **OrcaSlicer was not found**: install it, or give the full path of its
  program under Settings. Leave the field empty to search again.
- **Slicing or building fails**: the page gives OrcaSlicer's own reason.
  See also the known problems under "Which printers work".
- **A new job from a very large model is slow**: OrcaSlicer is importing
  millions of triangles. **Cancel building** stops it and keeps nothing.

## Reporting a problem

Please use the **Issues** page of this project on GitHub, not
AccessSlice's. Helpful things to include:

- What you pressed, what you heard, and what you expected.
- The end of the Diagnostics page. It names your files and folders, so
  read it before you paste it.
- Your printer model, your OrcaSlicer version and your screen reader.

Printed something? Please report that too, whether it worked or not.

## How AI is used

All code added since the fork from AccessSlice is written by AI, and not all
of it has been reviewed by a person.
[How AI is used in this project](docs/ai-use.md) says more, also about the
original AccessSlice code.

## For developers

The program is Python 3.13 using only the standard library, with
server-rendered HTML pages. pywebview adds the window on Windows, and
cascadio reads STEP files.

### Tasks

`mise tasks` lists them all. The main ones:

- `mise run dev` - in a browser tab, with a console.
- `mise run window` - in its own window (Windows).
- `mise run serve` - as a server for your network.
- `mise run serve:local` - as a server only this computer can open, for
  example through an SSH tunnel.
- `mise run test` - the full test suite.
- `mise run test:one tests.test_engine` - chosen tests.
- `mise run build` - the Windows program and its installer.

Without mise, `python app/orca_accessible_wrapper.py` starts the
development mode with any Python 3.13; STEP files need
`pip install cascadio`.

### Running the tests

The tests never touch your real settings. Those that slice for real are
skipped when OrcaSlicer is not installed. `tests/README.md` describes what
each file covers.

GitHub runs them on Linux and Windows for every pull request, and builds
the Windows program too (`.github/workflows/tests.yml`). There, a missing
OrcaSlicer fails the run. The run's summary page counts the skipped tests
and says why each was skipped.

After every merge to `main` the same tests run again, and the installer
they tested becomes the
[development build](https://github.com/jareds/orca-accessible-wrapper/releases/tag/development).
It is always at that address and nobody has tried it by hand. The
Diagnostics page names the commit it was built from.

### Building the installer

On Windows, after `mise run bootstrap`:

    mise run build
    mise run test:packaged

The first makes the program in `packaging\dist\Orca-Accessible-Wrapper\` and
the installer `packaging\output\Orca-Accessible-Wrapper-Setup-<version>.exe`;
the second tests the built program. `packaging/README.md` covers code
signing, what to check by hand and how to make a release.

### Project layout

- `app/` - the program:
  - `orca_accessible_wrapper.py` - the development entry point (browser tab).
  - `orca_accessible_wrapper_window.py`, `appwindow.py` - the installed program's
    entry point: its own window, the server stopped when it closes.
  - `server.py` - the local web server and routing.
  - `servermode.py` - running as a server without a window.
  - `uploads.py` - files sent by the browser's file button.
  - `webui.py` - every screen as accessible server-rendered HTML.
  - `slicer_project.py` - the open project, staged changes, safe
    saving.
  - `settings_catalog.py` - plain-language knowledge about settings. The
    `orca_*.json` files beside it hold what was read from OrcaSlicer's
    source code.
  - `orca_program.py` - where OrcaSlicer is, and which versions are
    verified.
  - `orca_presets.py`, `orca_opc.py` - its library of printers, print
    profiles and filaments.
  - `orca_engine.py`, `build_job.py`, `newjob.py` - slicing and building
    new projects with its engine.
  - `saved_settings.py` - the settings a user saved under a name.
  - `toolpath.py`, `preview.py` - the layer-by-layer preview.
  - `viewport.py` - the 3D view of the plate.
  - `config_store.py` - the saved configuration.
  - `step_mesh.py` - STEP models meshed before the slicer's engine
    builds the project.
  - `diagnostics.py` - the activity log behind the Diagnostics page.
  - `static/` - the stylesheet (light and dark), the app's script, the
    3D view and preview scripts, and the vendored Three.js (MIT).
- `tests/` - the automated test suite.
- `testdata/` - test projects made from our own models. Some were saved
  from other slicers, before the fork.
- `packaging/` - the PyInstaller spec, the Inno Setup script, the
  build script and the icon.
- `scripts/` - the OrcaSlicer downloads, the test run on GitHub, and the
  list of OrcaSlicer's own choices.
- `tools/` - the 3MF text-editing tool.
- `mise.toml` - the development tasks.

### Contributing

See `CONTRIBUTING.md`: the two rules (accessibility is a shipping
requirement; every bug found by hand becomes a test first), how to
run and test the code, and the licence of contributions.

Principles the code follows:

- **Accessibility is a shipping requirement, not a feature.** Every
  control labelled, keyboard-operable, screen-reader tested.
- **Visually clear too** - large readable text, strong contrast, dark
  mode, a clean layout.
- **No second-class settings.** Every slicer setting is editable, not
  just a curated subset.
- **Safe by default.** Backups and verification on every save.
- **A real program.** The Windows installer needs no Python, no command
  line and no internet.

## Licence

Orca-Accessible-Wrapper is free software under the **GNU General Public License,
version 3** (see `LICENSE`). You may use it, study it, change it and
share it; if you distribute a changed version, it must stay under the
same licence with its source available. Copyright 2026 Edis Adilovic for
AccessSlice, and the contributors to this fork for their changes.
Bundled third-party components and their licences are listed in
`THIRD_PARTY_NOTICES.md`.
