# Architecture Decision Records

Why this repository looks the way it does. One decision per file, at
`NNNN-kebab-title.md`.

## Index

| ADR | Title | Status | Date |
|-----|-------|--------|------|
| [0001](0001-two-design-artifacts-split-by-lifetime.md) | Two design artifacts, split by lifetime | Accepted, narrowed by ADR-0018 | 2026-08-12 |
| [0002](0002-architecture-doc-fixed-slots-for-structure.md) | `architecture.md` uses fixed slots for structure, free-form for behaviour | Accepted | 2026-08-12 |
| [0003](0003-one-writer-for-the-design-record.md) | The design record has exactly one writer | Accepted | 2026-08-12 |
| [0004](0004-always-on-rule-is-orientation-not-enforcement.md) | The always-on rule is orientation, not enforcement | Accepted | 2026-08-12 |
| [0005](0005-bootstrap-architecture-never-reconstruct-adrs.md) | Bootstrap architecture from code; never reconstruct ADRs | Accepted | 2026-08-12 |
| [0006](0006-record-locations-are-discovered.md) | Record locations are discovered, not hardcoded | Accepted | 2026-08-18 |
| [0007](0007-cross-repo-stores-are-configured-not-discovered.md) | Cross-repo stores are configured, not discovered | Accepted | 2026-09-18 |
| [0008](0008-the-stores-agents-md-is-the-contract.md) | The store's `AGENTS.md` is the contract | Accepted | 2026-09-18 |
| [0009](0009-backlog-items-are-the-truth-the-toc-is-derived.md) | Backlog items are the truth; the TOC is derived | Accepted | 2026-10-03 |
| [0010](0010-other-repositories-are-read-at-origin-head-never-pulled.md) | Other repositories are read at `origin/HEAD`, never pulled | Accepted | 2026-10-21 |
| [0011](0011-backlog-ops-moves-the-card-on-a-configured-board.md) | `backlog-ops` moves the card on a configured board | Accepted | 2026-10-27 |
| [0012](0012-skill-changes-are-verified-by-local-behavioural-evals.md) | Skill changes are verified by local behavioural evals | Accepted | 2026-10-27 |
| [0013](0013-skill-work-builds-on-superpowers-and-skill-creator.md) | Skill work builds on superpowers and skill-creator | Accepted | 2026-10-31 |
| [0014](0014-eval-results-count-per-plugin-and-case-version.md) | Eval results count per plugin version and case version | Accepted | 2026-11-02 |
| [0015](0015-the-plugin-ships-no-jira-client.md) | The plugin ships no Jira client | Accepted | 2026-11-04 |
| [0016](0016-the-closed-loop-is-a-thin-conductor-over-sdd.md) | The closed loop is a thin conductor over superpowers' SDD | Accepted | 2026-11-05 |
| [0017](0017-the-board-format-belongs-to-board-py.md) | The board's format belongs to `board.py` | Accepted | 2026-11-05 |
| [0018](0018-requirements-are-binding-where-sphinx-needs-is-in-use.md) | Requirements are a binding design artifact where sphinx-needs is in use | Accepted | 2026-11-08 |
| [0019](0019-an-adrs-need-mirrors-its-markdown-header.md) | An ADR's need mirrors its Markdown header | Accepted | 2026-11-10 |
| [0020](0020-the-loops-scripts-run-on-the-machine-and-map-container-worktrees.md) | The loop's scripts run on the machine and map container worktrees | Accepted | 2026-11-18 |
| [0021](0021-the-gate-checks-patch-coverage-with-the-target-from-codecov-yml.md) | The gate checks patch coverage with the target from codecov.yml | Accepted | 2026-11-19 |
| [0022](0022-backlog-items-have-a-yaml-header-older-items-keep-their-form.md) | Backlog items have a YAML header; older items keep their form | Accepted | 2026-11-30 |
| [0023](0023-asf-is-a-library-with-two-kinds-of-users.md) | `asf` is a library with two kinds of users | Accepted | 2026-12-24 |
| [0024](0024-ready-is-a-status-of-the-item.md) | Ready is a status of the item | Accepted | 2026-12-28 |

---

## Notes

- **This index is derived.** Where it disagrees with the files, the files win
  and the index is regenerated. [The backlog](../backlog/README.md) follows the
  same rule since [ADR-0009](0009-backlog-items-are-the-truth-the-toc-is-derived.md).
- **Numbers are sequential and never reused.** Four digits, zero-padded.
- **An accepted ADR is immutable.** A changed mind is a new ADR that supersedes
  it. The only permitted edit to an existing ADR is its `**Status**` line at
  supersede or narrowing time.
- **Statuses**: `Proposed` → `Accepted` | `Rejected`, and later
  `Superseded by ADR-NNNN`. Rejected ADRs stay in the log — "we considered this
  and said no" is as useful a record as a yes.
  A later ADR that takes over part of the scope leaves the rest in force:
  `Accepted, narrowed by ADR-NNNN`.
- **What earns an ADR** — all three must hold: the consequences outlive the
  change, a competent engineer could have chosen otherwise, and the reason is
  not recoverable from the code. Rationale that fails the test belongs in the
  backlog item's `Scope Decisions` field, or nowhere.
- **Links point one way.** An ADR names the backlog item that produced it; the
  item is not required to link back.
- ADRs `0001`–`0005` were written by hand while designing
  [XAS-027](../backlog/xas-027.md), before the `design-record` skill existed to
  write them. [XAS-027f](../backlog/xas-027f.md) reconciles them against what
  the skill produces.
