# ADR-0022: Backlog items have a YAML header; older items keep their form

**Status**: Accepted
**Date**: 2026-11-30
**Related**: [XAS-106](../backlog/xas-106.md), [ADR-0009](0009-backlog-items-are-the-truth-the-toc-is-derived.md)

## Context

An item kept its fields in bold label lines (`**Status**: Open`) and a Done
item carried a `✅ DONE -` marker in its heading. The script found the fields
with patterns of its own, and the text sections were bold labels, not
headings. A YAML header is the common form for metadata in Markdown: editors,
static site generators and other backlog tools read it without a custom
parser.

Every existing backlog, this repository's included, holds its items in the
bold label form, and the plugin is installed into other repositories. The
change could not break any of them.

## Decision

- A new item carries its fields in a YAML header and its text in `##`
  chapters. An item with a header has no done marker in its heading.
- `backlog.py` tells the two forms apart by the first line of the file: `---`
  opens a header, anything else is an older item. It reads both and writes
  each item back in its own form. `new` writes only the header form.
- Existing items are not migrated. A backlog may hold both forms at once.
- The script reads only the header keys it needs, with the standard library.

The keys, the chapters and their order are specified in `refinement`'s
`references/backlog-format.md`, not here.

## Alternatives considered

- **Migrate every existing item to the header form.** Every backlog that
  installs the plugin would have needed the migration, and the change was
  required not to break any of them. Reading both forms costs a branch in the
  script; a migration would touch backlogs this repository does not own.
- **Parse the header with a YAML library.** The plugin has no dependencies
  and keeps it that way; the script needs only `status` and `priority`.

## Consequences

- Both forms live on in the script, the format reference and the skills, for
  as long as any older item exists anywhere. A backlog can be mixed, and its
  table of contents and epic cascade work across the forms.
- The header is read by line patterns, not by a YAML parser: a value is taken
  as it stands, quotes stripped, so a comment after a value becomes part of
  it. That holds while `new` writes the headers.
- The escape hatch is cheap: because the first line tells the forms apart, a
  migration can still be added later as a command of its own, without
  changing how either form is read.
