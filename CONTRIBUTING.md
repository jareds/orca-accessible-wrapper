# Contributing to Orca-Accessible-Wrapper

Thank you for helping. Orca-Accessible-Wrapper exists so that blind and low-vision
makers can prepare 3D prints without anyone's help, and every
contribution is judged by that purpose first.

## The two rules

1. **Accessibility is a shipping requirement, not a feature.** Every
   control labelled and keyboard-operable, nothing that exists only as
   a picture, results announced where the user is, focus never lost.
   The suite's contrast and navigation checks must stay green, and a
   change to anything a screen reader meets needs a screen-reader
   check before it ships.
2. **Every hand-found bug becomes a permanent test first.** Then the
   fix. The suite is stdlib-only, offline and hermetic; keep it so.

## Choosing what to work on

Work starts from a [GitHub issue](https://github.com/jareds/orca-accessible-wrapper/issues).

- The priority labels say what comes first. `blocked` and
  `needs decision` mean that something else has to happen before the
  work starts.
- Write "Closes #" and the issue's number in the pull request, so that
  merging it closes the issue. Write "Part of #" if some of it is left.
- What turns up along the way and belongs to another change gets its own
  issue.

## Working on the code

- Set up with [mise](https://mise.jdx.dev): `mise trust`, `mise install`,
  `mise run bootstrap`. It brings Python, the packages and OrcaSlicer, on
  Windows (from an elevated terminal) and Linux.
- Run it with `mise run dev` (a browser tab), `mise run window` (its own
  window, Windows only) or `mise run serve` (a server for your network).
- Run the tests with `mise run test`. The checks that slice for real need
  OrcaSlicer; the rest need nothing and never touch your settings.
- Keep settings values as the slicer stores them; never reformat a
  value behind the user's back.
- Plain words on screen. Technical detail goes to the diagnostics log.
- Nothing may leave the user's machine, except to the Bambuddy address the
  user entered, and only when they press a button for it. No telemetry,
  ever.
- One change per commit, with a message that says what changed and
  why. The history is the project's audit trail.

## Licence of contributions

Orca-Accessible-Wrapper is licensed under the GNU General Public License,
version 3 (see `LICENSE`). By contributing you agree to the following,
and nothing more:

1. **Your contribution is yours to give.** You wrote it, or you have
   the right to submit it under these terms.
2. **It is licensed under GPL-3.0**, like the rest of Orca-Accessible-Wrapper.

You accept these terms by submitting a pull request or a patch. If
you cannot accept them, say so in the pull request and we will talk;
an issue report or a bug description needs no agreement at all.

## Reporting a problem

Say what you pressed, what your screen reader said, and what you
expected, and paste the end of the Diagnostics page (Home, then
Diagnostics). That is enough to fix nearly anything. The log names your
files and folders, so read it before you paste it.
