# Issue tracker: the backlog in `docs/backlog/`

Issues, specs and tickets of this repository are backlog items: one Markdown file per item in
`docs/backlog/`, prefix `XAS`. GitHub issues and `.scratch/` are not used. This file tells
skills that speak of "the issue tracker", such as `to-spec` and `to-tickets`, what that means
here. The item format is defined in
[backlog-format.md](../../plugins/xxthunder-dev-skills/skills/refinement/references/backlog-format.md);
read it before writing an item.

| The skill says | Here |
|---|---|
| spec | a top-level item, `XAS-120` |
| ticket of a spec | a substory of that item, `XAS-120a`, `XAS-120b`, … |
| ticket without a spec | a top-level item |
| parent | the ID without its letter; write no reference to it |
| blocking edge, "Blocked by" | the header key `blocked_by` |
| label `ready-for-agent` | not applied, see [Ready](#ready) |

## The script

`backlog.py` allocates IDs, writes the skeleton and keeps the table of contents. Run it from
the repository root:

```bash
uv run plugins/xxthunder-dev-skills/scripts/backlog.py <command>
```

- **Create an item**: `new "<title>"`, for a ticket of a spec `new "<title>" --parent XAS-120`.
  It prints the path of the new file. Add `--priority High|Medium|Low` when the author named
  one; a ticket takes the priority of its spec.
- **List items**: `show` prints ID, status, priority and title of every item.
- **Read an item**: `docs/backlog/xas-120a.md`, the ID in lower case. For a substory, read its
  parent `xas-120.md` too.
- **Check**: `check` lists every problem and exits 0 when there is none.

A non-zero exit ends the step: show the message and stop. Leave the item's heading, its
`status:` and `docs/backlog/README.md` to the script.

## When a skill says "publish to the issue tracker"

1. Create the item with `new`. Create tickets in dependency order, blockers first, so that
   each `blocked_by` names an ID that exists.
2. Replace the skeleton's placeholders. The item's chapters replace the skill's own template:
   use the tables below.
3. Run `check`.
4. Show the author the paths and leave the files uncommitted. Commit after the author's
   approval, as `docs(backlog): …`.

### A spec becomes a top-level item

| Section of the spec | Place in the item |
|---|---|
| Problem Statement | `## Description`, at its start |
| Solution | `## Summary` as one user story; the details in `## Description` |
| User Stories | `## Description`, under `### User stories`: only those that say something new |
| Implementation Decisions | `## Scope decisions` |
| Testing Decisions | `## Technical notes`, under `### Testing`, with the seams agreed with the author |
| Out of Scope | `## Scope decisions`, as "Not included: …" |
| Further Notes | `## Technical notes` |

`## Acceptance criteria` is required and has no section in the spec: derive it from the
solution and the user stories. Each criterion can be checked, and holds for the whole.

### A ticket becomes a substory

| Section of the ticket | Place in the item |
|---|---|
| What to build | `## Summary` as one user story; the end-to-end behaviour in `## Description` |
| Acceptance criteria | `## Acceptance criteria` |
| Blocked by | header key, `blocked_by: [XAS-120a]`; leave the key out when nothing blocks |

Do not copy the spec's text into its tickets: the parent holds it.

## When a skill says "fetch the relevant ticket"

Read the item as above. Its answers and decisions stand in the item itself; there are no
comments. Where a skill would add a comment, write the result into the chapter it belongs to:
a decision into `## Scope decisions` with its date, a finding into `## Technical notes`.

## Ready

Every new item starts as `Open`, whatever the skill says about `ready-for-agent`. An item
becomes ready for an agent only through refinement and with the author's approval. The format
has no status for it yet; [XAS-113a](../backlog/xas-113a.md) adds one.

## Closing

The author closes an item, or asks for it. A skill that finishes a ticket reports that it is
done and leaves its status and its criteria as they are.
