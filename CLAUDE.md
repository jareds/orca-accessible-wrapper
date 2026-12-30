# Orca-Accessible-Wrapper

A local web app that makes OrcaSlicer usable with a screen reader.
The rules for all work here are in CONTRIBUTING.md:

@CONTRIBUTING.md

## Working with Claude

- Work starts from a GitHub issue. "Add it as a task" means a new issue
  with a priority label.
- Commit, push or open a pull request only when asked. One branch and
  one pull request per change, from an up-to-date `main`.
- Use mise for every tool: `mise run <task>` if there is a task
  (`mise tasks` lists them), otherwise `mise exec -- <command>`.
  One test module: `mise run test:one tests.test_name`. Run the whole
  suite before a pull request.
- Check claims about OrcaSlicer against the real program that
  `mise run bootstrap` installs, or its source code for that version.
- Say what was not checked. Claude cannot listen to a screen reader,
  so a person has to do that check.
