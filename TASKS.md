# Tasks

Work still to do, most important first. Delete a task when it is done.

## 1. Merge this branch into `main`

`main` still holds the code from before the fork. All the work since is
on `orca-accessible-wrapper`.

- Run the full tests, then merge. `main` has no commits that this branch
  lacks, so there should be nothing to resolve.
- Push `main` to GitHub, and check that it is the default branch there
  and shows this program's README.
- From then on, start each task on a new branch from `main` and bring it
  in with a pull request.

## 2. Fix the `test:one` and `test:packaged` commands

`mise run test:one` and `mise run test:packaged` fail before running any
test: `ModuleNotFoundError: No module named 'support'`. Python does not
look in the `tests` folder for the shared helper, `tests/support.py`.
`mise run test` is not affected.

- Likely fix: in `mise.toml`, under `[env]`, add `PYTHONPATH = "tests"`.
  Setting it by hand worked for one test module.
- Check both commands. Without a built Windows program,
  `test:packaged` should skip its tests, not fail.

## 3. Test on Windows

Nothing has been tried on Windows since the fork.

- Set it up from the source code, following "Getting started on Windows"
  in `README.md`.
- Run `mise run window`. Check with a screen reader that the window
  opens, Browse works, a project can be made and sliced, and the G-code
  can be downloaded.
- Run `mise run test`.
- Run `mise run build`, then `mise run test:packaged`.
- Install the result and go through "Checking a build by hand" in
  `packaging/README.md`.
- Fix what turns up, then update the notes in `README.md` and
  `packaging/README.md` that say Windows is untested.

## 4. Run the tests on every pull request

A GitHub Actions workflow, on every pull request and every push to
`main`.

- Linux: `mise run bootstrap`, then `mise run test`, with OrcaSlicer, so
  the tests that slice for real run too.
- Windows: the same tests, then build the program and run
  `mise run test:packaged` (needs task 2).
- Find out how to get OrcaSlicer and Inno Setup on GitHub's Windows
  machines. `mise run bootstrap` uses winget, which may not work there.
- Keep the OrcaSlicer download in the cache between runs.
- Show how many tests were skipped, so a missing OrcaSlicer is noticed.
- Read-only permissions and no secrets: a pull request can hold anyone's
  code.
- Then require the check before a pull request can be merged.

## 5. Upload files from the browser

In server mode a file has to be on the server already, and its path has
to be typed. The Browse button works only on Windows and only in the
program's own window.

Decided:

- Model files (STL, STEP, OBJ) are uploaded in both modes, with the
  browser's own file button, on the Start page and under "Add a model".
  It takes several files at once (see also task 6).
- Project files (3MF) are uploaded only in server mode. The upload goes
  into the projects folder, never replaces a project of the same name,
  and the page says that this copy is the one being edited. The windowed
  app keeps opening projects where they are, so saves go to the original.
- Typing a path still works in both modes. OrcaSlicer's location and the
  projects folder stay paths.

To do:

- The server reads only simple forms now. It must take large files
  without holding them in memory, and answer other pages meanwhile.
- Check file type and size, clean up file names, and set a size limit:
  server mode has no password, so anyone on the network could fill the
  disk.
- Delete an uploaded model once it is in the project, and whatever is
  left of a failed or cancelled upload.
- Say in words that an upload is running, has finished or has failed.
- Check the file button with a screen reader, in a browser and in the
  Windows app window.
- Update `README.md`, which says there are no Browse buttons in server
  mode and that paths must be typed.

## 6. Saved presets

Named sets of settings that the user makes, to use when starting a
project or on a project that is already open.

Wanted:

- A new project starts from OrcaSlicer's defaults for the printer. It no
  longer copies the newest project for that printer.
- If saved presets exist for the printer, the Start page offers them,
  with OrcaSlicer's defaults as the first choice.
- Several model files can be added first and a preset applied afterwards.
- A preset sets the filament type, the build plate type and the other
  print settings.
- A preset never holds settings made for single objects. If the project
  has any, the page names those objects and their settings before saving,
  and the user can save without them or cancel.
- Applying a preset keeps the settings made for single objects. The
  Review page lists them.

Proposed, not decided yet:

- A preset is saved from an open project: "Save these settings as a
  preset", then a name. It can be renamed, replaced and deleted.
- It holds the names of OrcaSlicer's print profile and filaments, the
  build plate, and only the values the user changed from those.
- It belongs to one printer and nozzle.
- It leaves out what else belongs to the models: positions, copies,
  pauses.
- Applying it replaces all of the project's own print settings. The
  changes go to the Review page before anything is saved.
- Changing a preset later does not change projects already made with it.
- The Start page says which filament and build plate each choice gives,
  OrcaSlicer's defaults included.
- The Start page takes several model files. It takes one now, but the
  code that builds the project already accepts a list.
- To settle: a preset and a project with different numbers of filaments,
  and a clear name, since "preset" already means OrcaSlicer's own.

## 7. Match OrcaSlicer's own settings

The friendly names, dropdowns and tabs in `app/settings_catalog.py` were
modelled on Bambu Studio. Every setting in a project can be found on the
All settings tab, but in a test project with OrcaSlicer 2.5.4 only about
100 of 757 had a plain name and explanation.

- First, add the dropdown choices that are missing. They cannot be
  reached at all, because All settings uses the same lists. Found so
  far: seam position "aligned back", and at least ten infill patterns,
  among them 3D honeycomb, quarter cubic, Hilbert curve and lateral
  lattice. Check every dropdown, not only these two.
- Find out whether OrcaSlicer's own names, explanations and allowed
  values can be read from the program or its source code. Use them where
  there is no plain-language text yet, and keep ours where it is better.
- Put each print setting on the tab where OrcaSlicer has it. 88 of 426,
  flow rate among them, are only on All settings. Some of those are
  internal bookkeeping and can stay there.
- Add a test that finds missing choices when OrcaSlicer is updated.

## 8. Speeds for single objects

One object can have its own infill, walls or flow rate, but not its own
speeds or accelerations. OrcaSlicer stores those as lists, and
`stage_object_setting` in `app/slicer_project.py` refuses every list.

OrcaSlicer 2.5.4 does support it: with wall and infill speeds written
into the project file for one of two pins, only that pin printed slower.

- Allow the print settings that OrcaSlicer accepts for single objects,
  even when they are lists. Keep refusing filament and printer settings,
  such as nozzle temperature and the filament's flow limit.
- Offer the common speeds on the object's settings page, and the rest
  through its search.
- Say on the page that the first layer has its own speed settings. In
  the test they did not follow the object's wall and infill speeds.
- Check how the values are written for a printer with more than one
  nozzle. Only the A1 mini, with one value per list, was tried.
- Add a test that slices two objects and compares their speeds.

## 9. Show OrcaSlicer's warnings in the slice report

OrcaSlicer can finish a slice and still warn about it, for example that
the bed is too warm for the filament in a closed printer. The report
does not show these warnings.

## 10. A window of its own on Linux

On Linux the program runs only in a browser or as a server.

## 11. Send prints to Bambuddy

Send a sliced file to [Bambuddy](https://github.com/maziggy/bambuddy)
from the slice report, through its API. The download stays, and the
program still never talks to a printer itself.

Decided: it only sends. Progress, pausing and stopping stay in Bambuddy.

What Bambuddy 1.4.1 offers, read from its source code and not tried yet:

- Every request carries the API key in an `X-API-Key` header.
- `POST /api/v1/library/files` uploads the `.gcode.3mf` file.
- `POST /api/v1/queue/` queues it, with `library_file_id`, `printer_id`,
  `plate_id` and `ams_mapping`. With `manual_start` it waits in the
  queue until someone starts it. The older direct print address is gone.
- `GET /api/v1/printers/` lists the printers, and
  `GET /api/v1/printers/{id}/status` tells what is in each AMS slot.
- The key needs permission to read status, manage the library and queue.

Proposed, not decided yet:

- Settings has Bambuddy's address, the API key and a Test button. The
  key is never shown again, logged or put in a project. Without these
  settings, nothing about Bambuddy appears elsewhere.
- Before sending, a page says in words: the file, printer, plate, time
  and grams, and for each filament in the file which AMS slot will feed
  it, with what Bambuddy says is loaded there. The user can change the
  slot. A different material or colour is pointed out.
- Two buttons: send and print, or send and wait in the queue.
- A file sliced for another printer model, or before the last save, is
  refused or clearly warned about.
- Afterwards the page says what Bambuddy answered. If the answer is
  lost, it says so and does not send again by itself, so nothing prints
  twice.
- Tests use a stand-in for Bambuddy and never start a real print.
- Update `README.md`, which says the program cannot send prints and
  contacts no printer or website.

## 12. Open a sliced file in Bambu Connect

For people with a Bambu Lab printer who do not use Bambuddy.

Decided: only in the windowed app. In server mode the file is on another
computer than Bambu Connect, so the button is not shown.

- First, check Bambu Connect with a screen reader, from a file handed
  over to the print being sent. If it cannot be used that way, drop this
  task: the last steps all happen there.
- Add "Open in Bambu Connect" to the slice report for Bambu Lab
  printers. It opens Bambu Lab's documented link, with the path and name
  URL-encoded:
  `bambu-connect://import-file?path=...&name=...&version=1.0.0`
  (<https://wiki.bambulab.com/en/software/bambu-connect>).
- Say what to do when Bambu Connect is not installed. The documented
  link reports nothing back, so never say that a print was sent.
- Say that Bambu Connect reportedly cannot use a printer in Developer
  Mode, which Bambuddy needs. Check this first.
- On 2026-12-29 Bambu Connect was a beta for Windows and macOS, with
  Linux in development.

## 13. A development build after every merge to `main`

Instead of nightly builds: it is always up to date, and nothing is built
when nothing has changed.

- After a merge to `main`, once the tests pass, build the Windows
  installer.
- Publish it as one GitHub pre-release, "Development build", always at
  the same address. Each build replaces the one before, so nothing piles
  up.
- If two merges come close together, the newer one must win.
- Show the commit in the file's description and on the Diagnostics page,
  so a bug report says which build it was. The version number alone is
  the same for all of them.
- Say on the page that it is a test build and is not signed.
- Allow starting it by hand.

## 14. Build and publish a release

- Pushing a version tag, such as `v0.1.0`, runs the tests, builds the
  Windows installer and attaches it to a draft GitHub release with a
  checksum. A person checks the draft and publishes it.
- Stop if the tag does not match `app/version.py`.
- AccessSlice's tags (`v1.4.1` and older) are in the repository's
  history. They must not start a release.
- The first releases are unsigned, so Windows may warn people who
  download the installer. Say so on the release page. Task 15 fixes it.
- Update `README.md`, which says there is no ready-made installer.

## 15. Sign the Windows releases

Use SignPath Foundation (<https://signpath.org>), which signs open-source
projects for free. Windows then shows "SignPath Foundation" as the
publisher. Its conditions: <https://signpath.org/terms.html>, read on
2026-12-29.

Before applying:

- The repository is public, releases are built by GitHub Actions
  (task 14), and at least one release is out. SignPath signs only what
  has already been released in the same form.
- Ask SignPath about two points that could stop it. This is a fork, and
  they have extra rules for modified versions of other projects. The
  bundle also holds Microsoft's WebView2 and C++ runtime files, and
  SignPath allows only open-source parts and system libraries
  (`THIRD_PARTY_NOTICES.md`).
- Turn on two-factor sign-in for GitHub and SignPath.
- Add a "Code signing policy" section to `README.md` and the release
  page, with the wording SignPath asks for, who approves releases, and
  the privacy statement.
- The maintainer applies: it is an agreement in their name.

Then:

- Add signing to the release workflow. Both programs are signed before
  the installer is built, then the installer and its uninstaller. Keep
  SignPath's token in GitHub's secrets.
- Every signing has to be approved by a person. So development builds
  (task 13) stay unsigned, unless SignPath offers something for them.
- Check the signatures on Windows, and whether Windows still warns.

If SignPath says no, `packaging/README.md` lists paid services that the
build already supports.

# Possible enhancements

Ideas, not planned yet.

## Describe a project with many plates in text

For large builds such as HomeRacker, which can need 20 plates or more:
say in text which plates there are, which model files go on each, and how
many of each. The program builds the whole project from that, instead of
the user adding and moving objects one at a time.

One possible form, to type on a page or load from a text file:

    folder: /home/me/stls/homeracker

    plate 1: Connectors
    12 x connector.stl
    20 x lockpin.stl

    plate 2: Supports
    4 x support.stl

What was tried on 2026-12-29 with OrcaSlicer 2.5.4: its command line
takes such a list as a JSON file (`--load-assemble-list`), with the
plates, their names, the files and the counts, and arranges each plate.

- 20 plates with 59 pins came out right in one run. The project opened
  in this program, and one of its plates was sliced.
- 36 plates worked and 37 were refused, so a bigger build has to be
  split into several projects.
- With 400 pins on one plate it stopped, saying only that arranging
  failed. The program has to say which plate is too full.

Decided: when a plate is too full, the program stops, names the plate
and says what does not fit. It then offers to put the rest on new plates
right after it. The later plates get new numbers, and the program lists
which number each one had and has now. Nothing is moved unless the user
chooses that.

To work out:

- Check the whole text before building, and report every mistake with
  its line number: a missing file, a bad count, a plate given twice.
- Read the finished project back and say what is on each plate, so it
  can be compared with the text.
- STEP files, which the command line refuses, and models that need
  turning first.
- Save the text, so the project can be changed and built again.
- A filament for each line, and a saved preset for the project (task 6).
- Slicing 20 plates and handing over the results, one file or many.
