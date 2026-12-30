# How AI is used in this project

This page is about how the code is made. The program itself contains no AI
and sends nothing to an AI service.

## Why I work this way

I make this program because I need it myself. Having AI write the code is
what makes it possible for me to have it. I accept less review here than I
would in my job, in exchange for a tool I can use now. Please do not take
this project as an example of how I work as a professional programmer.

## Code added since the fork

All code added to this repository since I forked it from
[AccessSlice](https://github.com/Accessible3D-Edis/AccessSlice) in December
2026 is written by AI. That includes the tests. I use
[Claude Code](https://claude.com/claude-code), made by Anthropic. I decide
what gets worked on and what gets merged.

Commits written with Claude normally say so at the end of their message, in
a line that starts with "Co-Authored-By: Claude". The rules I give it are in
[CLAUDE.md](../CLAUDE.md) and [CONTRIBUTING.md](../CONTRIBUTING.md).

## What I review

**I do not promise that I have reviewed the code.** I review some of it in
detail, I skim some of it, and I merge some of it without looking at it at
all. Nothing marks which is which.

## What is tested

When a pull request has instructions for testing by hand, I follow them
before I merge it. That checks what the change does, not how the code is
written.

Automatic tests run on Linux and Windows for every pull request, and they
have to pass before it can be merged. The tests are written by AI too, so
they can miss a mistake or share it. They also cannot tell how a page sounds
in a screen reader.

I cannot test everything by hand. As I write this, OrcaSlicer has over 700
settings and lists over 1,000 printers, counting each nozzle size.

If that is not enough checking for what you want to do, please read the code
yourself first. Check the G-code before you print it, as the
[README](../README.md) says.

## Code from the original AccessSlice

I cannot speak for how AI was used in AccessSlice. It appears that it was
used for at least some of the development: 5 of the 10 commits this project
started from name Claude as a co-author. I found no AI policy and no other
documentation about it in the original code.

## Contributions written with AI

There is no policy for these yet. I know that it is missing, and I will come
back to it if I get contributions.

## Found a mistake?

Please [open an issue](https://github.com/jareds/orca-accessible-wrapper/issues).
