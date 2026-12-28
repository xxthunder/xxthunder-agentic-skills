---
status: Open
priority: Medium
component: "`plugins/xxthunder-dev-skills` (`scripts/asf/backlog.py`, `skills/backlog-ops`), `docs/agents/issue-tracker.md`"
related: [XAS-112, XAS-106]
---

# [XAS-113a] An item can be Ready for an agent, and backlog.py names the next free one

## Summary

As the author, I want to mark a refined item as Ready for an agent, and a command that names the next Ready item nothing blocks, so that a runner such as Sandcastle finds its work without judging the backlog itself.

## Description

An item is Open, In Progress, Done or Superseded today. Whether it is refined stands nowhere. `blocked_by` is an optional header key that no script reads. A runner that looks for work would have to guess both.

### The status Ready

`Open → Ready → In Progress → Done`. Ready means: refined, approved by the author, not started. A field says who may take it:

| `ready_for` | Meaning |
| --- | --- |
| `agent` | an agent may take it without the author; the author may too |
| `human` | agents leave it alone |

An older item without a YAML header carries the same fields as label lines, `**Ready for**:` and `**Blocked by**:`; it is not migrated ([ADR-0022](../adr/0022-backlog-items-have-a-yaml-header-older-items-keep-their-form.md)).

### Setting and leaving Ready

`set-status XAS-120 Ready --for agent` sets it. The script refuses, writes nothing and names everything that is missing, unless all of these hold:

- the item is Open;
- it is neither an epic nor the ongoing refinement item;
- Summary and Description are filled, and there is at least one acceptance criterion; a placeholder of the skeleton does not count;
- the chapter `Open questions` is missing or empty: an answered question moves into `Scope decisions` or `Technical notes`;
- `--for` names `agent` or `human`;
- `blocked_by`, where present, names only IDs that `check` accepts. A missing key means that nothing blocks the item. A blocked item can be Ready; it waits.

When the item leaves Ready, in either direction, the script removes `ready_for`. `backlog-ops` runs the command, only after the author's yes, and lands the change on the default branch at once, like a pull. The author can still pull an Open item; only an agent without the author needs Ready.

### When a blocker is cleared

| The blocker is | The item is | `check` |
| --- | --- | --- |
| Done | free | nothing |
| Open, Ready or In Progress | blocked | nothing |
| Superseded | blocked | reports it, so that `blocked_by` is changed to the successor |
| an ID with this backlog's prefix, without an item | blocked | reports it |
| an ID with another prefix, without an item here | blocked, "cannot be checked here" | nothing |

### The next free item

`next-ready` prints one line in the format of `show`: the first item that is Ready with `ready_for: agent` and not blocked, by priority, then by the lowest ID.

- Nothing free: nothing on stdout, exit 0. Stderr says for each Ready item for an agent what it waits for.
- Exit 1 only for an error, such as a backlog that cannot be read.
- With `--repo` it reads the default branch of the remote after a fetch, like `show`. That is how a runner calls it.

### Epics

An Open epic stays Open while its substories are only Open or Ready, because Ready is not started. Today `set-status` moves the epic to In Progress as soon as a substory is anything but Open.

## Acceptance criteria

- [ ] `set-status ID Ready --for agent|human` sets the status and `ready_for` in both item forms; for each missing condition above it refuses, names it and leaves every file unchanged
- [ ] When an item leaves Ready for Open or In Progress, `ready_for` is gone, in both item forms
- [ ] An Open epic stays Open when a substory becomes Ready, and moves to In Progress when that substory is pulled
- [ ] `check` reports a Ready item that no longer meets the conditions, an item that became an epic included, and the blockers the table above names
- [ ] `next-ready` prints the item described above; tests cover the order, `ready_for: human`, each row of the blocker table, and a backlog with nothing free
- [ ] `next-ready --repo` sees a Ready item only after it is on the remote's default branch, and leaves the checkout unchanged
- [ ] The table of contents has a section `### Ready` between Open and In Progress only when an item is Ready; a backlog without one passes `check` unchanged
- [ ] `backlog-ops` sets Ready only after the author's yes, lands it on the default branch, and pulls an item from Open or Ready; eval cases cover it
- [ ] `backlog-format.md`, the epic cascade, the status legend, `docs/architecture.md` and [issue-tracker.md](../agents/issue-tracker.md) describe Ready, `ready_for` and `next-ready`; the legend no longer calls Open "Ready to be picked up"

## Scope decisions

Decided by the author on 2026-12-28:

- **Ready is a status, not a header key**: [ADR-0024](../adr/0024-ready-is-a-status-of-the-item.md). It replaces the key `ready: true` that [XAS-113](xas-113.md) planned.
- **`ready_for` with `agent` and `human`**, after the triage labels `ready-for-agent` and `ready-for-human` of Matt Pocock's skills.
- **No UAT scenarios needed for Ready.** They are a further condition of the night in XAS-113, which merges without the author. Until then the loop ends at the author's UAT.
- **Only Done clears a blocker.** The successor of a Superseded one may still be open.
- **A blocker in another repository keeps the item blocked.** `backlog.py` knows one backlog, and in doubt no agent starts. The author removes such a blocker by hand once it is done; resolving it through the registry can follow in `board.py`.
- **The order is priority, then ID, within one repository.** A rank across repositories belongs to a later board, which can use the same rule for "free".
- **Only `backlog-ops` sets Ready.** `refinement` gets no part in it: items come from Matt Pocock's chain, and the skill may go.
- Not included: the runner, its pull and its Sandcastle setup ([XAS-112](xas-112.md), XAS-113); changes to the board file; `next-ready` in the public interface of `asf`.

## Technical notes

- **Update the plugin on every machine before the first item becomes Ready.** An older version refuses the whole table of contents with `unknown status 'Ready'`, so every `new` and `set-status` in that backlog fails there.
