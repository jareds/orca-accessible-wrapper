# Orca-Accessible-Wrapper test suite

Run everything from the project root:

    python -m unittest discover -s tests -v

No extra packages are needed - the suite is stdlib-only, like the app.
The STEP checks (test_step_mesh.py) mesh real STEP files only when
cascadio is installed (`pip install cascadio`) and are skipped otherwise.
The checks against the real OrcaSlicer run when it is installed.

## What the suite guarantees

- **The engine** (`test_engine.py`): 3MF zip round-trips, forward-slash
  entry names (backslash names corrupt the file for the slicer), and
  structural verification that really catches broken JSON, broken XML,
  and missing entries.
- **The session** (`test_project_session.py`): opening and reading the
  committed H2C test project, staging of settings / moves / extruders /
  filament maps / presets, the mm-or-% Studio-parity question,
  and the full save pipeline - backup beside the file,
  verification, restore-on-failure, and the
  `different_settings_to_system` slot bookkeeping that Bambu Studio
  silently discards edits without.
- **One object's own settings** (`test_object_settings.py`): only what
  OrcaSlicer reads from an object is offered, speeds and accelerations
  too, and the real OrcaSlicer prints only that object at its own speed.
  The list is in `app/orca_object_settings.json`; after a change of the
  OrcaSlicer version a test fails until
  `python scripts/read_orca_object_settings.py` has read it again.
- **The catalog** (`test_settings_catalog.py`): every curated key
  really exists in the test project (typo guard), control typing
  (checkboxes only for known booleans), and the Studio-verified tab
  placements.
- **The preset library** (`test_orca_presets.py`, `test_orca_opc.py`):
  every shipped maker's printers listed, inheritance resolved through a
  preset's own file first, the presets that fit a printer (by list and
  by condition), stand-ins for defaults that do not fit, the user's own
  presets, key scopes, both of OrcaSlicer's library layouts, and - with
  OrcaSlicer installed - usable presets for every one of its printers.
- **OrcaSlicer's program** (`test_orca_program.py`): its settings folder
  and which versions are announced as unverified.
- **Slicing** (`test_orca_engine.py`): the job against a fake engine -
  success, failure reasons, cancel, timeout, pruning - and the real one
  when it is installed.
- **Saved settings** (`test_saved_settings.py`): what is kept under a name
  and what is not, new projects that start from it, sliced for real
  too, and using, renaming and deleting saved settings.
- **Setup and printers** (`test_printers.py`): the first run from setup
  to the printer list to the tour, wrong programs refused, the list by
  maker and by search, adding and removing, and the Start page.
- **Bambuddy** (`test_bambuddy.py`, `test_send_print.py`): its address and
  API key, the connection test, the choice of AMS slots, and sending, with
  every way it can go wrong, against a stand-in (`fake_bambuddy.py`) written from
  Bambuddy's source code. The key is never shown, logged, or sent to
  another address.
- **Backups** (in the session and HTTP suites): every save keeps the
  version it replaced, retention prunes to the newest ten, restore
  swaps the file back (proven on disk), the restore is itself backed
  up, staged changes are dropped with an announcement, and path
  tricks in a posted backup name are rejected.
- **Multi-plate projects** (`test_multiplate.py`): plate membership
  and the verified grid layout, replating with exact round trips,
  per-plate filament maps staying independent, unreliable layouts
  announced and blocking replating, and - when the local multi-plate
  specimens are present - read-only checks against real 36-plate and
  21-plate Studio projects.
- **Rotation and scaling** (`test_transforms.py` plus HTTP checks):
  exact matrices for the 90-degree and 200% cases, move + rotate +
  scale combining in one save, scale round trips back to identity,
  3D-rotated objects reporting honestly, and friendly errors for
  nonsense values.
- **Automatic placement** (`test_autoplace.py`): the transform
  conventions and the rotation builder on exact cases, the shelf
  packer (separation, margins, keepout corner, honest refusal), the
  lie chooser on synthetic boxes (flat stays, sideways flips, an
  edge-balanced cube falls flat), and the real Benchy end to end -
  the parsed mesh sits at exactly z = 0 (validating the whole
  transform chain), the saved Benchy keeps its designer's lie, a
  tilted copy is stood back onto the plate, a stacked pair arranges
  apart and survives save/reopen, scaling keeps the bottom on the
  plate, and the Placement buttons work over real HTTP.
- **Per-object overrides** (`test_object_settings.py` plus HTTP
  checks): the committed Studio-saved specimen reads back exactly as
  written, staging/removal/save round-trips work (including creating a
  block for objects without one), companion infill keys stage and
  remove together, globals and the preset-diff bookkeeping stay
  untouched, and the written lines match Studio's own format.
- **Edge projects** (`test_edge_projects.py`): multi-object,
  empty-plate, multi-plate, odd-list-shape, future-key, unicode-name,
  and broken-archive projects all open (or refuse in a friendly way),
  render every page, and stay editable where that makes sense.
- **The stale-file guard** (in the session and HTTP suites): an
  outside save (OrcaSlicer rewriting the open 3MF) is detected,
  saving/restoring/sending refuse while stale and the outside version
  survives untouched, the warning banner appears and clears, and
  reload picks up the disk truth while naming the staged changes it
  dropped.
- **Graceful failure** (`test_diagnostics.py` and parts of the session
  and HTTP suites): the diagnostics log (ordering, rotation, tracebacks,
  never raising), the open-time structure sanity notes (extra plates,
  unreadable transforms, missing metadata - and zero notes for the
  clean test project), locked-file saves restoring the project
  byte-identical, and the unexpected-error page keeping raw tracebacks
  off the screen and in the log.
- **Pre-flight warnings** (`test_preflight.py`): the supports check
  built 2026-09-02 - overhang measuring on synthetic boxes (resting,
  floating, tilted against two thresholds, scaled), the three real
  projects from three printers (the H2C Benchy
  with staged edits, the X1C cane's per-object override, the K2 Plus
  Dodecagon), honest silence for a missing mesh,
  the rule-of-thumb fallback for an unreadable threshold, the cache,
  and the Slice-and-send page over HTTP in all three states. Plus
  the head-crash class for by-object printing: convex outlines and
  the gap between them, two Benchies on the H2C in every layout
  (rod band, clearance radius, lid limit, the print-last wording,
  separate plates, missing numbers) and the K2 Plus Dodecagon
  with the older clearance-radius spelling.
  And the cheap set: floating and sunk objects (auto-orient setting
  them down, over HTTP too), taller than the printer, the real
  cane's tiny foot with the brim-dependent fix and raft exemption,
  spiral vase with two objects on a plate.
- **The design system** (`test_design.py`): WCAG contrast of every
  text-on-background pair the stylesheet uses, computed for the light
  AND the dark theme (4.5:1 text, 3:1 control boundaries and the
  focus ring); no colour defined only for dark mode; the focus ring,
  the wrapping rule and the layout breakpoints still there; the
  shared header navigation on every page; extra scripts only where
  asked for.
- **The 3D view** (`test_viewport.py`): the scene description is a
  TRUE mirror - staged moves, turns and sizes come out as the very
  numbers the save writes, the edge-overhang flag follows the staged
  position and the pre-flight footprint, filament colours per
  extruder, the mesh blob's header and triangles match the parsed
  mesh and are packed once; two-plate projects (only the shown plate
  carries meshes, a staged move-to-plate moves the object in the
  view, the plate chooser); the Placement page hides the canvas from screen readers while
  keeping every operation a real control; the routes and the
  vendored Three.js over HTTP; and, when the private 36-plate
  specimen is on this machine, that the page renders without reading
  a mesh and one plate's shapes are ready in seconds.
- **The sliced preview** (`test_toolpath.py`): the parse of real sliced
  output in both comment styles (layers, heights, feature kinds,
  arcs as chords, wipes and travel never counted as extrusion, layer
  start times from M73), the binary payload's layout with and
  without travel, the spoken facts and the layer sentence, plate
  choice inside a multi-plate output, the once-per-file parse cache
  with failure in words, and the page over HTTP in all its states
  (no slice yet, preparing with self-refresh, ready with real
  controls and the canvas hidden, a chosen layer without JavaScript,
  the report's link, a plain G-code file, an unreadable file).
- **The whole app over HTTP** (`test_server_http.py`): every editor
  page renders with its jump heading, staging and the question flow
  work end to end, save returns to the right page and the file on disk
  proves it, static file path traversal is blocked, and closed-session
  routes redirect home.

- **Only the app's own window is served** (`RequestOriginTests` in
  `test_server_http.py`): a Host header naming another server is
  refused (DNS rebinding), a POST with another site's Origin,
  Referer or Sec-Fetch-Site is refused with nothing changed and the
  attempt logged, and the headers the app's own page sends pass.
- **Uploads** (`test_uploads.py`): a form with files read without
  holding them in memory, safe file names, the limits on type, size, number
  and disk space, nothing left after a refused, failed or cancelled
  upload, an uploaded project never replacing another, several models in
  one project, and other pages answering meanwhile. The script that shows
  the progress is not run by the tests.
- **OrcaSlicer's choices** (`test_orca_choices.py`): every setting with
  fixed choices is a dropdown with exactly the values OrcaSlicer offers,
  and every on/off setting is a checkbox. The lists are in
  `app/orca_choices.json`; after a change of the OrcaSlicer version a test
  fails until `python scripts/read_orca_choices.py` has read them again.
- **OrcaSlicer's explanations** (`test_orca_texts.py`): every setting a
  person meets has a name of its own and an explanation, ours or
  OrcaSlicer's. OrcaSlicer's are in `app/orca_texts.json`; after a change
  of the OrcaSlicer version a test fails until
  `python scripts/read_orca_texts.py` has read them again.
- **The app window** (`test_appwindow.py`): the launcher the packaged
  program runs - the server answers only while the window is open
  and stops the moment it closes, a busy preferred port is skipped,
  no free port is a spoken message, a window that cannot open falls
  back to the browser with the reason, `--serve` runs headless. The
  window itself is never opened: a stand-in function plays the user.
- **Copies, removal, add a model, new plates** (`test_object_ops.py`):
  full-object copies, structure and verification, numbering, removal with
  cleanup and the last-object guard, a new plate with a reliable
  grid, objects following their plate when the grid grows, no overlap
  between things staged one after the other, the spill
  onto new plates, the honest arrange message, add-model through the
  fake engines with staging cleanup, and the Placement routes.
- **The tour** (`test_tour.py`): on every page and after the first
  setup only, and every editor tab's link to its section.
- **OrcaSlicer's tabs** (`test_orca_tabs.py`): every print setting is on
  the tab where OrcaSlicer has it, brim, skirt and raft on Adhesion aside.
  Its layout is in `app/orca_tabs.json`; after a change of the OrcaSlicer
  version a test fails until `python scripts/read_orca_tabs.py` has read
  it again.
- **The signing step** (`test_packaging_signing.py`): the build
  script's code-signing command from a local configuration - unsigned
  without one, the digest / timestamp / certificate arguments, Inno
  Setup's spelling of the same command, bad configurations refused;
  signtool is never run.
- **No terminal window** (`test_noconsole.py`): the no-window flag
  for console helpers (such as powershell), a real launch accepting it, and a read of every app
  source file proving each subprocess call passes it.
- **The packaged program** (`test_packaged.py`): the built
  `Orca-Accessible-Wrapper.exe` (from `packaging\build.py`) started headless with
  a sandboxed `%APPDATA%` and driven over HTTP - every runtime file
  shipped, the setup page, a project opened through
  the bundled 3MF engine, the version on Diagnostics, the exe
  windowed and version-stamped. Skipped when no build exists.
- **GitHub's test run** (`test_run_tests.py`): skipped tests counted by
  reason, and a run that skipped a test it must not skip, or found no
  tests, does not pass.
- **Publishing** (`test_release.py`): the version tag, and rules for the
  workflows on GitHub.
- **No private data** (`test_no_private_data.py`): no private
  network address and no printer-serial-shaped token in any tracked
  text file; no path into a user's own Windows profile in the public
  files or inside the test projects; no slicer account number in a
  test project.

## Hermetic by construction

Tests never touch your real configuration or OrcaSlicer's:

- Orca-Accessible-Wrapper's config path and `%APPDATA%` are pointed into a
  throwaway sandbox for the duration of each test.
- A fake OrcaSlicer (stub program + miniature preset library built in
  `support.py`) stands in for the real install.
- The committed test project is always copied first; `testdata/` is
  never written to.
- Nothing is opened beyond 127.0.0.1.

## Optional extras

- With OrcaSlicer installed, a few checks run against its real preset
  library and its real engine (they are skipped otherwise).
- Set `ORCA_WRAPPER_EXTRA_PROJECT` to the path of another saved project
  to run an open-stage-save smoke test against a copy of it as well.
