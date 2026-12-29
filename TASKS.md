# Tasks

Work still to do, most important first. Delete a task when it is done.

## 1. Test on Windows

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

## 2. Choose the filament and build plate on the Start page

A new project copies these from the newest project for the same printer,
or takes OrcaSlicer's defaults. Either can be wrong for what is loaded,
and nothing on the Start page says so.

## 3. Show OrcaSlicer's warnings in the slice report

OrcaSlicer can finish a slice and still warn about it, for example that
the bed is too warm for the filament in a closed printer. The report
does not show these warnings.

## 4. A window of its own on Linux

On Linux the program runs only in a browser or as a server.
