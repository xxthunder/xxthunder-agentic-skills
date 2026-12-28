# ADR-0024: Ready is a status of the item

**Status**: Accepted
**Date**: 2026-12-28
**Related**: [XAS-113a](../backlog/xas-113a.md), [ADR-0009](0009-backlog-items-are-the-truth-the-toc-is-derived.md), [ADR-0022](0022-backlog-items-have-a-yaml-header-older-items-keep-their-form.md)

## Context

A runner that starts agents without the author needs to know which items are refined and
approved. The backlog did not say so: an Open item could be a one-line idea or a finished
design.

Two plans for this contradicted each other. One added a header key `ready: true` and left
the status at Open. The other, made later, added a status between Open and In Progress.
The plugin runs in many repositories and on several machines, whose installed versions
differ, and most open items still have the older form without a YAML header.

## Decision

Ready is a status of the item, between Open and In Progress. An item is Ready when it is
refined and the author has approved it. A separate field says whether an agent may take it
or only a human.

The script sets the status and refuses it while the item does not meet the conditions. It
can check everything except the author's approval, which the skill asks for.

The conditions, the field and its values are specified in `refinement`'s
`references/backlog-format.md`, not here.

## Alternatives considered

- **A header key `ready: true` beside the status Open.** Older versions of the script would
  ignore it, so nothing would break before an update. But every reader would have to
  combine two fields, combinations such as "Done and ready" would be possible, and a pull
  would have to clean the key up. An older item has no header to hold it.
- **Readiness as a column of the board only.** The board reads an item's state from the
  item and keeps no copy. A runner in one repository would also need the board to find its
  work.

## Consequences

- An older version of the script does not know the status and refuses to write the table of
  contents of a backlog with a Ready item. Every machine has to be updated before the first
  item becomes Ready.
- Everything that treats "not Open" as "started" has to change, the epic cascade first: an
  epic with a Ready substory has not started.
- A tool that groups items by status, such as a web board, has to place Ready items, or
  they disappear from its view.
- The way back is cheap: set the Ready items to Open, and the backlog is again one that
  every version reads.
