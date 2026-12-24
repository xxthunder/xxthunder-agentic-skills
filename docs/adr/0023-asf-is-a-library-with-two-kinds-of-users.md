# ADR-0023: `asf` is a library with two kinds of users

**Status**: Accepted
**Date**: 2026-12-24
**Related**: [XAS-114](../backlog/xas-114.md), [ADR-0009](0009-backlog-items-are-the-truth-the-toc-is-derived.md), [ADR-0017](0017-the-board-format-belongs-to-board-py.md)

## Context

The rules for items (`backlog.py`) and for cards and their order (`board.py`) were
scripts that only the skills ran. Now a second kind of user needs the same rules: a
tool such as a web board over many backlogs. It does not run the scripts. It imports
their functions.

The skills run in every repository with a backlog, also on a machine that has no web
board. A web board needs the item's epic and its text, which `backlog.py show` does not
print, and the plugin's install folder has the plugin's version in its path.

## Decision

- The code is the package `asf` in the plugin's `scripts/`, with the modules
  `asf.backlog` and `asf.board`. `scripts/backlog.py` and `scripts/board.py` stay as
  small launchers, so the skills keep their paths and their output.
- `asf/__init__.py` is the public interface, and it is read-only. The functions that
  write are not public.
- A consumer installs the distribution `asf-backlog` from git at a fixed commit. The
  interface may change with any commit. The version stays `0`, and the commit is the
  version.
- The scripts stay in this plugin. The board's format still belongs to the board
  script ([ADR-0017](0017-the-board-format-belongs-to-board-py.md)); only its place
  moved into the package.

## Alternatives considered

- **Move the scripts into the web board's repository.** The skills would then need an
  installed web board.
- **A third repository for the scripts.** One more repository with releases, and the
  plugin would have to download its own scripts.
- **JSON output of the scripts.** The web board imports the functions instead.
- **Top-level modules `backlog` and `board`.** A consumer could not use those names
  itself.
- **Publish to PyPI.** An unrelated package `asf` exists there, which an installer would
  take if the git source were missing. The distribution is named `asf-backlog` and is
  not published.

## Consequences

- The skills and a consumer can run different versions of the rules at the same time,
  each its own.
- A consumer must pin a commit and read the diff of `asf/__init__.py` when it moves the
  pin.
- A test that installs the package needs the network.
