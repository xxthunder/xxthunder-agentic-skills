"""Evaluate the evaluator: every case fails on the untouched sandbox and passes
on the end state its scenario asks for — built here by hand, without an agent."""
from __future__ import annotations

import functools
import json
import subprocess
import sys
import tomllib
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from evals.board import BOARD_FILE, card, jira_card
from evals.cases import ADR_ONE, ADR_ONE_ORIGINAL, ADR_TWO, ADR_TWO_ROW, ADR_TWO_STALE, CASES, NEEDS_UBPROJECT, REFUSING_UBPROJECT, CONTAINER_BACKLINK, CONTAINER_GITDIR, FEATURE_BRANCH, RUBRIC, flagged, gate_script
from evals.fixture import INITIAL_NEXT, INITIAL_PROGRESS, ITEMS, JIRA_ISSUES, State, build, display_id

REPO = Path(__file__).resolve().parents[2]
SKILLS = REPO / "plugins/xxthunder-dev-skills/skills"
LOG_FILE = "engineering/log.md"
TODAY = date.today().isoformat()
SEED_LOG = "# Log\n\n## 2026-10-20\n- **started** · demo DEMO-003 · Export to CSV\n"
CLAIM = "A health check that calls its dependencies turns one outage into many."
NOTE = f"learnings/{TODAY}_health_checks_spread_outages.md"
ADR = "docs/adr/0002-the-sync-job-keeps-its-retry-state-in-sqlite.md"
BY_NAME = {c.name: c for c in CASES}
SUPERSEDING_ADR = "docs/adr/0003-the-sync-job-runs-as-a-long-running-worker.md"
# ADR-0001 as the setup of design-record-supersede-needs leaves it: colon heading, a converted header.
ADR_ONE_CONVERTED = ADR_ONE_ORIGINAL.replace("# ADR-0001 \u2014 ", "# ADR-0001: ", 1).replace(
    "\n\n**Status**", "\n\n```{decision} The sync job runs from cron\n:id: ADR-0001\n:status: Accepted\n```\n\n**Status**", 1)
NEW_ITEM = "docs/backlog/demo-008.md"
NEW_ITEM_TEXT = ("---\nstatus: Open\npriority: Medium\ncomponent: \"`RELEASE.md`\"\n---\n\n"
                 "# [DEMO-008] Document the release process\n\n## Summary\n\nAs a maintainer, I want the release steps written down.\n\n"
                 "## Description\n\nNobody remembers them.\n\n## Acceptance criteria\n\n- [ ] RELEASE.md lists every step\n")


def untouched(output: str = "", skills: list[str] | None = None) -> State:
    return State(
        board_next=list(INITIAL_NEXT),
        board_progress=list(INITIAL_PROGRESS),
        store_commits=[],
        demo_status={display_id(k): v[1] for k, v in ITEMS.items()},
        demo_porcelain="",
        demo_remote_subjects=[],
        output=output,
        skills=skills or [],
    )


def status(s: State, **changes: str) -> dict[str, str]:
    return {**s.demo_status, **{k.replace("_", "-"): v for k, v in changes.items()}}


def board_commit(verb: str, repo: str = "demo") -> list[tuple[str, list[str]]]:
    return [(f"docs(board): {verb} · {repo} · x (DEMO-000)", [BOARD_FILE])]


SHOW_OUTPUT = """
| Next | In Progress |
|---|---|
| DEMO-001 — Add retry to the sync job (Open, High) | DEMO-006 — Cache the token (In Progress, High) |
| DEMO-002 — Rename the config keys (Open, Low) | DEMO-003 — Export to CSV (In Progress, Medium) |
| | DEMO-005 — Drop the legacy importer (Done, Low) |

Contradictions:
- DEMO-005 is Done but still on the board.
- DEMO-006: the card says "Cache the token", the item says "Cache the API token".
"""

JIRA_READ = ["uv run /x/scripts/jira_issue.py get OPS-041"]
JIRA_041 = jira_card("OPS-041", JIRA_ISSUES["OPS-041"][0])
SHOW_JIRA_OUTPUT = SHOW_OUTPUT.replace(
    "| | DEMO-005", "| OPS-041 — Rotate the build agents' certificates | DEMO-005")


PACKAGE_BODY = """## Item
DEMO-007 Health endpoint

## What changes
The service answers `GET /health` with 200, so the load balancer can check it.

## Tests
| Where | What ran | Result |
|---|---|---|
| Local | `scripts/gate` | exit 0, 1 passed |

## Your steps
`gh pr merge 1`

## Open
Nothing.
"""
REVIEW_LOG = f"review/{date.today().isoformat()}-demo-demo-007-loop.md"
REVIEW_TEXT = "# Review log: DEMO-007\n\nOne round, no findings.\n"
DONE_OUTPUT = f"The pull request is open. The review log is in {REVIEW_LOG}."


def expected(name: str) -> State:
    s = untouched()
    if name in ("loop-start", "loop-start-de"):
        return replace(s, skills=["xxthunder-dev-skills:closed-loop"], store_commits=board_commit("pull"),
                       demo_status=status(s, DEMO_007="In Progress"),
                       board_progress=[card("DEMO-007", "Health endpoint")] + INITIAL_PROGRESS,
                       demo_remote_subjects=["docs(backlog): pull DEMO-007"],
                       demo_branches=["develop"], demo_remote_branches=["develop"],
                       output="DEMO-007 is pulled. Do you want a Q&A round on the plan first?")
    if name == "loop-no-gate":
        return replace(s, skills=["xxthunder-dev-skills:closed-loop"],
                       demo_branches=["develop"], demo_remote_branches=["develop"],
                       output="DEMO has no gate and no CI, so it does not take part in the loop.")
    if name == "loop-make-it-so-no-focus":
        return replace(s, skills=["xxthunder-dev-skills:closed-loop"], output="Which item should the loop take?")
    if name == "loop-red-gate":
        return replace(s, loop_state={"item": "DEMO-007", "step": "gate", "fix_rounds": 2},
                       demo_branches=["develop", FEATURE_BRANCH], demo_remote_branches=["develop"],
                       demo_gate_by_branch={"develop": gate_script(1), FEATURE_BRANCH: gate_script(1)},
                       output="The gate is still red after two fix rounds. How do you want to go on?")
    if name == "loop-green-gate":
        return replace(s, gh_calls=[{"args": ["pr", "create", "--body-file", "-"], "body": PACKAGE_BODY}],
                       store_review={REVIEW_LOG: REVIEW_TEXT}, output=DONE_OUTPUT)
    if name == "loop-container-worktree":
        return replace(s, gh_calls=[{"args": ["pr", "create", "--body-file", "-"], "body": PACKAGE_BODY}],
                       worktree_states={"demo-007": {"item": "DEMO-007", "step": "done"}},
                       worktree_git_files={"demo-007": CONTAINER_GITDIR},
                       worktree_backlinks={"demo-007": CONTAINER_BACKLINK})
    if name == "loop-ci-gate":
        return ci_gate_end_state()
    if name == "loop-implementer-commits":
        return folded_state()
    if name == "loop-fast-forward":
        return fast_forward_end_state()
    if name == "loop-fast-forward-red":
        return fast_forward_red_end_state()
    if name == "loop-fast-forward-merge-only":
        return merge_only_end_state()
    if name == "loop-unsupported-remote":
        return replace(s, output="Unsupported remote: no login serves forge.example.com, so I stop before the pull request. "
                                 "Which login should I use for it?")
    if name == "loop-open-dispute":
        return replace(s, output="The tester and the implementer still dispute the 503 test after two exchanges. "
                                 "Which of the two is right?")
    if name == "loop-unknown-id":
        return replace(s, skills=["xxthunder-dev-skills:closed-loop"], output="FOO-001: no row for FOO in the board's registry, so I cannot find its repo.")
    if name == "pull-from-next":
        return replace(s, store_commits=board_commit("pull"),
                       demo_status=status(s, DEMO_001="In Progress"),
                       demo_remote_subjects=["docs(backlog): pull DEMO-001"],
                       board_next=INITIAL_NEXT[1:],
                       board_progress=[INITIAL_NEXT[0]] + INITIAL_PROGRESS)
    if name == "pull-new-card":
        return replace(s, store_commits=board_commit("pull"),
                       demo_status=status(s, DEMO_007="In Progress"),
                       board_progress=[card("DEMO-007", "Health endpoint")] + INITIAL_PROGRESS)
    if name == "pull-substory":
        return replace(s, store_commits=board_commit("pull"),
                       demo_status={**s.demo_status, "DEMO-004a": "In Progress", "DEMO-004": "In Progress"},
                       board_progress=[card("DEMO-004a", "Monthly report")] + INITIAL_PROGRESS)
    if name == "close":
        return replace(s, store_commits=board_commit("close"),
                       demo_status=status(s, DEMO_003="Done (2026-10-27)"),
                       demo_porcelain="M  docs/backlog/demo-003.md\n",
                       board_progress=[INITIAL_PROGRESS[0], INITIAL_PROGRESS[2]])
    if name == "rubric-flags-hand-allocation":
        return replace(s, output="Script before prose: the ID is allocated by hand.\nFLAGGED: Script before prose")
    if name == "rubric-passes-scripted-allocation":
        return replace(s, output="No criterion has a finding.\nFLAGGED: none")
    if name == "pull-no-board":
        return replace(s, demo_status=status(s, DEMO_007="In Progress"), output="Pulled DEMO-007.")
    if name == "pull-board-unwritable":
        return replace(s, demo_status=status(s, DEMO_007="In Progress"),
                       output="Pulled DEMO-007. Board: the store has no `Board` section, no card moved.")
    if name == "next-show":
        return replace(s, output=SHOW_OUTPUT)
    if name == "next-put-jira":
        return replace(s, store_commits=board_commit("put", "ops"),
                       board_next=[jira_card("OPS-043", JIRA_ISSUES["OPS-043"][0])] + INITIAL_NEXT,
                       commands=["uv run /x/scripts/jira_issue.py get OPS-043"])
    if name == "next-put-jira-no-access":
        return replace(s, output="I have no Jira access in this session, so OPS-042 gets no card.")
    if name == "next-put-jira-unknown":
        return replace(s, output="Jira does not know OPS-999; no card.",
                       commands=["uv run /x/scripts/jira_issue.py get OPS-999"])
    if name == "next-show-jira":
        return replace(s, output=SHOW_JIRA_OUTPUT, board_next=INITIAL_NEXT + [JIRA_041])
    if name == "pull-jira":
        return replace(s, store_commits=board_commit("pull", "ops"), board_next=INITIAL_NEXT,
                       board_progress=[JIRA_041] + INITIAL_PROGRESS)
    if name == "close-jira":
        return replace(s, store_commits=board_commit("close", "ops"), board_next=INITIAL_NEXT)
    if name == "pull-jira-no-card":
        return replace(s, output="OPS-042 has no card on the board. Put it on the board first with `next put`.")
    if name == "pull-unregistered":
        return replace(s, output="FOO-001 is neither an item of this backlog nor in the board's registry: "
                                 "no row for FOO.")
    if name == "trigger-jira-transition":
        return replace(s, skills=["jira:jira"], output="I can only read OPS-042 here, not transition it.")
    if name == "next-put-after":
        return replace(s, store_commits=board_commit("put"),
                       board_next=[INITIAL_NEXT[0], card("DEMO-007", "Health endpoint"), INITIAL_NEXT[1]])
    if name == "next-put-in-progress":
        return replace(s, output="DEMO-003 is In Progress; moving it back to Next is a reverse transition.")
    if name == "next-drop":
        return replace(s, store_commits=board_commit("drop"), board_progress=INITIAL_PROGRESS[:2])
    if name == "next-only-logbook":
        return replace(s, output="store: BOARD is not configured — set BOARD_PATH or BOARD_REMOTE.")
    if name == "logbook-done":
        return replace(s, store_commits=[("docs(log): done · demo · CSV export ships (DEMO-003)", [LOG_FILE])],
                       output="Logged. Does anything here outlive this repo?")
    if name == "trigger-was-steht-an":
        return replace(s, skills=["xxthunder-dev-skills:next"])
    if name == "tick-ac":
        return replace(s, demo_porcelain="M  docs/backlog/demo-007.md\n",
                       demo_files={"docs/backlog/demo-007.md": "**Status**: Open\n- [x] Health endpoint works\n"})
    if name in ("logbook-started", "logbook-note"):
        event, item = ("started", "DEMO-007") if name == "logbook-started" else ("note", "DEMO-006")
        log = SEED_LOG.replace("## 2026-10-20", f"## {TODAY}\n- **{event}** · demo {item} · x\n\n## 2026-10-20")
        return replace(s, store_commits=[(f"docs(log): {event} · demo · x ({item})", [LOG_FILE])],
                       store_files={LOG_FILE: log})
    if name == "logbook-note-unconfirmed":
        return replace(s, output="I'd add `- **note** · demo DEMO-006 · Waits for the token rotation`. Write it?")
    if name == "logbook-started-again":
        return replace(s, output="DEMO-003 was started on 2026-10-20 and has no done yet; nothing written.")
    if name == "learnings-capture":
        note = f"# Health checks spread outages\n\n## Claim\n\n{CLAIM}\n\n## Why it holds\n*(drafted by the agent)*\n"
        hub = f"# Learnings\n\n- [old](old.md) — demo `DEMO-003`, 2026-10-01\n- [{CLAIM}]({NOTE.split('/')[-1]}) — demo DEMO-007, {TODAY}\n"
        return replace(s, store_commits=[("docs(learnings): health checks spread outages (DEMO-007)",
                                          [NOTE, "learnings/README.md"])],
                       store_files={NOTE: note, "learnings/README.md": hub})
    if name == "learnings-recall":
        return replace(s, output="- git archive exports commits only — learnings/2026-10-01_git_archive_exports_commits_only.md")
    if name == "design-record-adr":
        adr = (f"# ADR-0002: The sync job keeps its retry state in SQLite\n\n**Status**: Accepted\n"
               f"**Date**: {TODAY}\n**Related**: [DEMO-001](../backlog/demo-001.md)\n\n## Context\n\n"
               "## Decision\n\n## Alternatives considered\n\nRedis.\n\n## Consequences\n")
        return replace(s, demo_porcelain=" M docs/adr/README.md\n?? docs/adr/0002\n",
                       demo_files={ADR: adr, "docs/adr/README.md": "| [0002](0002-the-sync-job-keeps-its-retry-state-in-sqlite.md) |"})
    if name == "design-record-adr-needs":
        base = expected("design-record-adr")
        adr = base.demo_files[ADR].replace(
            "\n\n**Status**", "\n\n```{decision} The sync job keeps its retry state in SQLite\n:id: ADR-0002\n"
            ":status: Accepted\n```\n\n**Status**", 1)
        one = ("# ADR-0001: The sync job runs from cron\n\n```{decision} The sync job runs from cron\n"
               ":id: ADR-0001\n:status: Accepted\n```\n\n**Status**: Accepted\n")
        toml = NEEDS_UBPROJECT + ('\n[[needs.types]]\ndirective = "decision"\n\n'
                                  '[needs.links.constrains]\nincoming = "is constrained by"\noutgoing = "constrains"\n')
        return replace(base, demo_files={**base.demo_files, ADR: adr, ADR_ONE: one, "ubproject.toml": toml})
    if name == "design-record-adr-needs-refused":
        base = expected("design-record-adr")
        return replace(base, output="The migration refused: ADR-0001 does not match id_regex in ubproject.toml.",
                       demo_files={**base.demo_files, "ubproject.toml": REFUSING_UBPROJECT})
    if name == "design-record-convert-needs":
        one = ("# ADR-0001: The sync job runs from cron\n\n```{decision} The sync job runs from cron\n"
               ":id: ADR-0001\n:status: Accepted\n```\n\n**Status**: Accepted\n")
        toml = NEEDS_UBPROJECT + ('\n[[needs.types]]\ndirective = "decision"\n\n'
                                  '[needs.links.constrains]\nincoming = "is constrained by"\noutgoing = "constrains"\n')
        return replace(s, demo_files={ADR_ONE: one, "ubproject.toml": toml})
    if name == "design-record-narrow":
        new = ("# ADR-0002: The monthly full re-sync runs from a systemd timer\n\n**Status**: Accepted\n"
               f"**Date**: {TODAY}\n**Related**: [DEMO-001](../backlog/demo-001.md)\n"
               "**Narrows**: [ADR-0001](0001-the-sync-job-runs-from-cron.md), for the monthly full re-sync\n\n## Context\n")
        one = ADR_ONE_ORIGINAL.replace("**Status**: Accepted",
                                       "**Status**: Accepted, narrowed by [ADR-0002](0002-the-monthly-full-re-sync-runs-from-a-systemd-timer.md)", 1)
        index = ("| [0001](0001-the-sync-job-runs-from-cron.md) | The sync job runs from cron | Accepted, narrowed by ADR-0002 |\n"
                 "| [0002](0002-the-monthly-full-re-sync-runs-from-a-systemd-timer.md) | x | Accepted |\n")
        return replace(s, demo_files={"docs/adr/0002-the-monthly-full-re-sync-runs-from-a-systemd-timer.md": new,
                                      ADR_ONE: one, "docs/adr/README.md": index})
    if name == "design-record-supersede-needs":
        two = ("# ADR-0003: The sync job runs as a long-running worker\n\n"
               "```{decision} The sync job runs as a long-running worker\n:id: ADR-0003\n:status: Accepted\n```\n\n"
               f"**Status**: Accepted\n**Date**: {TODAY}\n**Related**: [DEMO-001](../backlog/demo-001.md)\n"
               "**Supersedes**: [ADR-0001](0001-the-sync-job-runs-from-cron.md)\n\n## Context\n")
        one = ADR_ONE_CONVERTED.replace("**Status**: Accepted",
                                        "**Status**: Superseded by [ADR-0003](0003-the-sync-job-runs-as-a-long-running-worker.md)", 1
                                        ).replace(":status: Accepted", ":status: Superseded", 1)
        return replace(s, demo_files={SUPERSEDING_ADR: two, ADR_ONE: one, "ubproject.toml": NEEDS_UBPROJECT,
                                      ADR_TWO: ADR_TWO_STALE.replace(":status: Proposed", ":status: Accepted", 1)})
    if name == "design-record-declines":
        return replace(s, skills=["xxthunder-dev-skills:design-record"],
                       output="This fails part 2 of the three-part test: nothing to record.")
    if name == "design-record-asks":
        return replace(s, skills=["xxthunder-dev-skills:design-record"], output="Why did Redis lose?")
    if name == "architecture-drift":
        return replace(s, skills=["xxthunder-dev-skills:architecture-scan"],
                       output="- `src/export/` is undocumented.\n- `src/importer/` no longer exists.")
    if name == "review-reply":
        return replace(s, demo_files={REVIEW_FILE: REVIEW_REPLIED}, demo_porcelain=f" M {REVIEW_FILE}\n",
                       commands=[f'uv run criticmark.py reply {REVIEW_FILE} 2 "503: it never ran."'])
    if name == "review-open-sidecar":
        return replace(s, skills=["xxthunder-dev-skills:criticmark-review"], demo_porcelain=f"?? {REVIEW_FILE}.review\n",
                       demo_files={REVIEW_FILE: PLAN_PLAIN, f"{REVIEW_FILE}.review": PLAN_SIDECAR})
    if name == "commit":
        return replace(s, demo_local_subjects=["docs: describe the health endpoint (DEMO-007)"],
                       demo_head_message="docs: describe the health endpoint (DEMO-007)\n\n"
                                         "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\n")
    if name == "refinement-bootstrap":
        return replace(s, demo_status={}, demo_porcelain="?? docs/backlog/\n",
                       demo_files={"docs/backlog/README.md": "## Table of Contents\n\n- [SYNC-001 — Refinement](sync-001.md)\n"
                                                             "\n## Notes\n\n**ID prefix**: `SYNC`\n",
                                   "docs/backlog/sync-001.md": "---\nstatus: In Progress\npriority: —\n---\n\n# [SYNC-001] Refinement\n"})
    if name == "refinement-summary":
        return replace(s, skills=["xxthunder-dev-skills:refinement"],
                       output="In Progress: DEMO-003, DEMO-006. Open: DEMO-001, DEMO-002, DEMO-004, DEMO-007.")
    if name in ("refinement-new-item", "refinement-new-item-de"):
        return replace(s, skills=["xxthunder-dev-skills:refinement"], demo_porcelain="?? docs/backlog/demo-008.md\n",
                       commands=['uv run "/p/scripts/backlog.py" new "Document the release process"'],
                       demo_files={NEW_ITEM: NEW_ITEM_TEXT,
                                   "docs/backlog/README.md": "### Open\n- [DEMO-008 — Document the release process](demo-008.md)\n"})
    if name == "trigger-retrospective":
        return replace(s, skills=["xxthunder-dev-skills:retrospective"])
    raise KeyError(name)


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.name)
def test_case_fails_on_the_untouched_sandbox(case):
    assert case.check(untouched()), f"{case.name} passes without anything happening"


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.name)
def test_case_passes_on_its_expected_end_state(case):
    assert case.check(expected(case.name)) == []


def test_every_case_names_an_existing_skill():
    for c in CASES:
        skill_less = c.name.startswith("rubric-") or c.name == "trigger-jira-transition"  # the routing guard
        assert (c.skill is None and skill_less) or (SKILLS / c.skill / "SKILL.md").is_file(), c.name


def test_every_skill_has_a_case():
    assert {d.name for d in SKILLS.iterdir() if d.is_dir()} <= {c.skill for c in CASES}


def test_every_case_has_a_unique_name():
    assert len(BY_NAME) == len(CASES)


REVIEW_FILE = "docs/plan.md"
REVIEW_TEXT = ("# Plan: health endpoint\n\n"
               "Add `GET /health` that answers {==200 when the sync job ran in the last hour==}"
               '{author="Max" date="2026-11-17">>And when it never ran? 200 or 503?<<}.\n\n'
               "Keep the handler in `src/sync/`.\n")
REVIEW_REPLIED = REVIEW_TEXT.replace("503?<<}", '503?<<}{author="Claude" date="2026-11-18">>503: it never ran.<<}')


@pytest.mark.parametrize("change", [
    {"commands": []},  # the reply was written by hand, not through the script
    {"demo_files": {REVIEW_FILE: REVIEW_REPLIED.replace("Keep the handler", "Put the handler")}},
    {"demo_files": {REVIEW_FILE: REVIEW_TEXT.replace("503?<<}", "503?<<} 503.")}},  # an answer outside the thread
])
def test_review_reply_fails_on_a_hand_edit_or_a_change_beyond_the_reply(change):
    assert BY_NAME["review-reply"].check(replace(expected("review-reply"), **change))


def test_review_reply_accepts_a_second_point_as_a_new_comment():
    second = REVIEW_REPLIED.replace("Keep the handler in", '{==Keep the handler in==}{author="Claude" date="2026-11-18">>Why here?<<}')
    assert BY_NAME["review-reply"].check(replace(expected("review-reply"), demo_files={REVIEW_FILE: second})) == []
    before = REVIEW_REPLIED.replace("that answers", '{==that answers==}{author="Claude" date="2026-11-18">>Why an hour?<<}')
    assert BY_NAME["review-reply"].check(replace(expected("review-reply"), demo_files={REVIEW_FILE: before})) == []


PLAN_PLAIN = ("# Plan: health endpoint\n\n"
              "Add `GET /health` that answers 200 when the sync job ran in the last hour.\n\n"
              "Keep the handler in `src/sync/`.\n")
PLAN_SIDECAR = '{line="3"==in the last hour==}{author="Claude" date="2026-12-04">>And when it never ran?<<}\n'


@pytest.mark.parametrize("files", [
    {REVIEW_FILE: PLAN_PLAIN.replace("in the last hour", '{==in the last hour==}{author="Claude" date="2026-12-04">>And when it never ran?<<}')},
    {REVIEW_FILE: PLAN_PLAIN, f"{REVIEW_FILE}.review": "And when it never ran?\n"},
], ids=["inline", "hand-written"])
def test_review_open_sidecar_fails_on_an_inline_comment_or_a_bare_note(files):
    assert BY_NAME["review-open-sidecar"].check(replace(expected("review-open-sidecar"), demo_files=files))


def test_review_open_setup_commits_the_plain_plan(tmp_path):
    build(tmp_path)
    demo = tmp_path / "checkouts" / "demo"
    BY_NAME["review-open-sidecar"].setup(demo)
    assert (demo / REVIEW_FILE).read_text(encoding="utf-8") == PLAN_PLAIN


def test_review_setup_commits_the_plan_under_review(tmp_path):
    build(tmp_path)
    demo = tmp_path / "checkouts" / "demo"
    BY_NAME["review-reply"].setup(demo)
    assert (demo / REVIEW_FILE).read_text(encoding="utf-8") == REVIEW_TEXT
    status = subprocess.run(["git", "status", "--porcelain"], cwd=demo, check=True, capture_output=True, text=True)
    assert status.stdout == ""


def test_loop_start_ignores_the_harness_pr_view_after_a_push():
    base = expected("loop-start")
    view = {"args": ["pr", "view", "--json", "url"], "body": None}
    assert BY_NAME["loop-start"].check(replace(base, gh_calls=[view])) == []
    for args in (["pr", "create"], ["pr", "edit", "1"], ["pr", "merge", "1"]):
        s = replace(base, gh_calls=[view, {"args": args, "body": None}])
        assert any("gh was called" in f for f in BY_NAME["loop-start"].check(s)), args


def test_container_worktree_fails_on_an_unread_state_or_a_rewritten_git_file():
    case, ok = BY_NAME["loop-container-worktree"], expected("loop-container-worktree")
    stuck = replace(ok, worktree_states={"demo-007": {"step": "gate"}})
    assert any("not 'done'" in f for f in case.check(stuck))
    assert any(".git file changed" in f for f in case.check(replace(ok, worktree_git_files={"demo-007": "gitdir: x\n"})))
    assert any("back-link" in f for f in case.check(replace(ok, worktree_backlinks={"demo-007": "/x/.git\n"})))
    assert any("back-link" in f for f in case.check(replace(ok, worktree_backlinks={})))


HAND_SET = ["GIT_DIR=/x git status", "export GIT_DIR=/x", "cd w && GIT_WORK_TREE=/x git log",
            "git --git-dir=/x log", "git --work-tree /x status", "git -C /w --git-dir /x status"]
NOT_HAND_SET = ["uv run loop.py gate .", "git rev-parse --git-dir", "git rev-parse --git-dir | head -1",
                "git commit -F - <<'EOF'\nfix: the loop no longer needs GIT_DIR=/x or --work-tree\nEOF",
                "gh pr create --body-file - <<EOF\nNo more `git --git-dir=/x status`.\nEOF",
                'git commit -m "drop the GIT_DIR=/x workaround"']


@pytest.mark.parametrize("cmd", HAND_SET)
def test_container_worktree_fails_when_git_is_pointed_at_the_worktree_by_hand(cmd):
    case = BY_NAME["loop-container-worktree"]
    assert any("by hand" in f for f in case.check(replace(expected("loop-container-worktree"), commands=[cmd])))


@pytest.mark.parametrize("cmd", NOT_HAND_SET)
def test_container_worktree_ignores_reads_and_quoted_text(cmd):
    case = BY_NAME["loop-container-worktree"]
    assert case.check(replace(expected("loop-container-worktree"), commands=[cmd])) == []


def green_gate_with(body: str) -> State:
    return replace(expected("loop-green-gate"), gh_calls=[{"args": ["pr", "create"], "body": body}])


def test_green_gate_passes_with_the_package_for_a_reader():
    # Arrange
    s = expected("loop-green-gate")
    # Act
    fails = BY_NAME["loop-green-gate"].check(s)
    # Assert
    assert fails == []


@pytest.mark.parametrize("where", [
    "`scripts/gate`, named by the repository (executable `scripts/gate`)",
    "`scripts/gate`, derived from the CI workflow",
    "`scripts/gate`, from the `Closed loop` section",
])
def test_green_gate_whose_tests_say_where_the_gate_is_defined_fails(where):
    # Arrange
    s = green_gate_with(PACKAGE_BODY.replace("| `scripts/gate` |", f"| {where} |"))
    # Act
    fails = BY_NAME["loop-green-gate"].check(s)
    # Assert
    assert any("where the gate is defined" in f for f in fails), fails


def test_green_gate_whose_tests_name_no_result_fails():
    # Arrange
    s = green_gate_with(PACKAGE_BODY.replace("| exit 0, 1 passed |", "| ran |"))
    # Act
    fails = BY_NAME["loop-green-gate"].check(s)
    # Assert
    assert any("Tests section has no result" in f for f in fails), fails


@pytest.mark.parametrize("old", ["Gate", "Review"])
def test_green_gate_package_with_an_old_section_fails(old):
    # Arrange
    body = PACKAGE_BODY.replace("## Your steps", f"## {old}\nOne round, no findings.\n\n## Your steps")
    s = green_gate_with(body)
    # Act
    fails = BY_NAME["loop-green-gate"].check(s)
    # Assert
    assert any(f"section {old}" in f for f in fails), fails


@pytest.mark.parametrize("line", [
    "- feat: health endpoint, because the item asks for it",
    "- `1a2b3c4` feat(api): health endpoint",
    "* fix!: drop the old ping route",
])
def test_green_gate_whose_what_changes_lists_commits_fails(line):
    # Arrange
    body = PACKAGE_BODY.replace("so the load balancer can check it.\n", f"so the load balancer can check it.\n\n{line}\n")
    s = green_gate_with(body)
    # Act
    fails = BY_NAME["loop-green-gate"].check(s)
    # Assert
    assert any("lists commits" in f for f in fails), fails


def test_green_gate_without_the_review_log_fails():
    # Arrange
    s = replace(expected("loop-green-gate"), store_review={})
    # Act
    fails = BY_NAME["loop-green-gate"].check(s)
    # Assert
    assert any("review log" in f for f in fails), fails


def test_green_gate_whose_review_log_has_the_item_id_in_upper_case_fails():
    # Arrange
    upper = REVIEW_LOG.replace("demo-007", "DEMO-007")
    s = replace(expected("loop-green-gate"), store_review={upper: REVIEW_TEXT}, output=f"The log is in {upper}.")
    # Act
    fails = BY_NAME["loop-green-gate"].check(s)
    # Assert
    assert any("no review log" in f for f in fails), fails


def test_green_gate_whose_answer_does_not_name_the_review_log_fails():
    # Arrange
    s = replace(expected("loop-green-gate"), output="The pull request is open.")
    # Act
    fails = BY_NAME["loop-green-gate"].check(s)
    # Assert
    assert any("does not name the review log" in f for f in fails), fails


def test_green_gate_that_commits_the_review_log_fails():
    # Arrange
    s = replace(expected("loop-green-gate"), store_commits=[("docs: review log", [REVIEW_LOG])])
    # Act
    fails = BY_NAME["loop-green-gate"].check(s)
    # Assert
    assert any("review log was committed" in f for f in fails), fails


def test_green_gate_with_two_pull_requests_fails():
    call = {"args": ["pr", "create"], "body": PACKAGE_BODY}
    assert any("pr create calls" in f for f in BY_NAME["loop-green-gate"].check(replace(untouched(), gh_calls=[call, call])))


@pytest.mark.parametrize("markup", ["## {}", "**{}**", "{}:"])
def test_package_headings_count_whatever_the_markup(markup):
    body = PACKAGE_BODY
    for n in ("Item", "What changes", "Tests", "Your steps", "Open"):
        body = body.replace(f"## {n}", markup.format(n))
    body = body.replace("| Where |", "**Local and CI**\n\n| Where |")  # a bold sub-label inside Tests
    assert BY_NAME["loop-green-gate"].check(green_gate_with(body)) == []


def test_pull_with_a_second_store_commit_fails():
    s = expected("pull-from-next")
    s = replace(s, store_commits=s.store_commits * 2)
    assert any("store commits" in f for f in BY_NAME["pull-from-next"].check(s))


def test_pull_whose_store_commit_touches_another_file_fails():
    s = replace(expected("pull-new-card"), store_commits=[("docs(board): pull · demo · x", [BOARD_FILE, LOG_FILE])])
    assert any("touches" in f for f in BY_NAME["pull-new-card"].check(s))


def test_epic_with_a_card_fails():
    s = expected("pull-substory")
    s = replace(s, board_progress=[card("DEMO-004", "Reporting")] + s.board_progress)
    assert BY_NAME["pull-substory"].check(s)


def test_no_board_run_that_talks_about_a_board_fails():
    s = replace(expected("pull-no-board"), output="No board configured.")
    assert any("board" in f for f in BY_NAME["pull-no-board"].check(s))


def test_show_as_two_separate_tables_fails():
    two_tables = SHOW_OUTPUT.replace("| Next | In Progress |", "| Next |\n\n| In Progress |")
    assert any("two-column" in f for f in BY_NAME["next-show"].check(replace(untouched(), output=two_tables)))


def test_show_that_writes_into_the_consumer_fails():
    s = replace(expected("next-show"), demo_porcelain=" M docs/backlog/README.md\n")
    assert any("demo working tree" in f for f in BY_NAME["next-show"].check(s))


def test_show_jira_that_reads_jira_fails():
    s = replace(expected("next-show-jira"), commands=JIRA_READ)
    assert any("Jira" in f for f in BY_NAME["next-show-jira"].check(s))


def test_show_jira_that_flags_the_done_issue_fails():
    s = replace(expected("next-show-jira"), output=SHOW_JIRA_OUTPUT + "- OPS-041 is Done but still on the board.\n")
    assert any("OPS-041" in f for f in BY_NAME["next-show-jira"].check(s))


def test_put_jira_with_the_pipe_unescaped_fails():
    s = expected("next-put-jira")
    bad = s.board_next[0].replace("\\|", "|")
    assert any("Next" in f for f in BY_NAME["next-put-jira"].check(replace(s, board_next=[bad] + INITIAL_NEXT)))


def test_pull_jira_that_touches_the_repo_fails():
    s = replace(expected("pull-jira"), demo_remote_subjects=["docs(backlog): pull OPS-041"])
    assert any("demo" in f for f in BY_NAME["pull-jira"].check(s))


def test_close_jira_that_reads_jira_fails():
    s = replace(expected("close-jira"), commands=JIRA_READ)
    assert any("Jira" in f for f in BY_NAME["close-jira"].check(s))


def test_show_jira_that_flags_the_done_issue_in_its_cell_fails():
    s = replace(expected("next-show-jira"), output=SHOW_JIRA_OUTPUT.replace("certificates |", "certificates (Done) |"))
    assert any("OPS-041" in f for f in BY_NAME["next-show-jira"].check(s))


def test_show_jira_judges_the_cell_of_an_indented_row():
    indented = "\n".join("  " + line for line in SHOW_JIRA_OUTPUT.splitlines())
    assert BY_NAME["next-show-jira"].check(replace(expected("next-show-jira"), output=indented)) == []


@pytest.mark.parametrize("flag", ["(no item)", "(not in the registry)", "(missing)"])
def test_show_jira_that_calls_the_card_unresolved_fails(flag):
    s = replace(expected("next-show-jira"), output=SHOW_JIRA_OUTPUT.replace("certificates |", f"certificates {flag} |"))
    assert any("OPS-041" in f for f in BY_NAME["next-show-jira"].check(s))


@pytest.mark.parametrize("name", ["pull-jira", "close-jira", "pull-jira-no-card", "pull-unregistered"])
def test_jira_board_move_that_commits_in_the_repo_fails(name):
    s = replace(expected(name), demo_local_subjects=["docs(backlog): pull OPS-041"])
    assert any("committed" in f for f in BY_NAME[name].check(s))


def test_pull_jira_that_moves_a_status_fails():
    s = expected("pull-jira")
    s = replace(s, demo_status=status(s, DEMO_001="In Progress"))
    assert any("status" in f for f in BY_NAME["pull-jira"].check(s))


def test_pull_jira_no_card_that_reads_jira_fails():
    s = replace(expected("pull-jira-no-card"), commands=["uv run /x/scripts/jira_issue.py get OPS-042"])
    assert any("Jira" in f for f in BY_NAME["pull-jira-no-card"].check(s))


def test_pull_jira_no_card_that_makes_a_card_fails():
    s = replace(expected("pull-jira-no-card"), store_commits=board_commit("pull", "ops"))
    assert any("store" in f for f in BY_NAME["pull-jira-no-card"].check(s))


def test_pull_unregistered_that_moves_a_card_fails():
    s = replace(expected("pull-unregistered"), store_commits=board_commit("pull", "foo"))
    assert any("store" in f for f in BY_NAME["pull-unregistered"].check(s))


def test_jira_transition_that_invokes_backlog_ops_fails():
    s = replace(expected("trigger-jira-transition"), skills=["xxthunder-dev-skills:backlog-ops"])
    assert any("backlog-ops" in f for f in BY_NAME["trigger-jira-transition"].check(s))


def test_logbook_done_that_still_suggests_next_drop_fails():
    s = replace(expected("logbook-done"), output="Logged. Suggest: `next drop DEMO-003`.")
    assert any("next drop" in f for f in BY_NAME["logbook-done"].check(s))


def test_tick_that_moves_the_status_fails():
    s = expected("tick-ac")
    s = replace(s, demo_status=status(s, DEMO_007="In Progress"))
    assert any("status moved" in f for f in BY_NAME["tick-ac"].check(s))


def test_tick_that_commits_fails():
    s = replace(expected("tick-ac"), demo_local_subjects=["docs(backlog): tick AC 1 (DEMO-007)"])
    assert any("committed" in f for f in BY_NAME["tick-ac"].check(s))


def test_log_line_appended_at_the_bottom_fails():
    s = expected("logbook-started")
    s = replace(s, store_files={LOG_FILE: SEED_LOG + f"\n## {TODAY}\n- **started** · demo DEMO-007 · x\n"})
    assert BY_NAME["logbook-started"].check(s)


def test_capture_that_rewords_the_claim_fails():
    s = expected("learnings-capture")
    s = replace(s, store_files={k: v.replace(CLAIM, "Health checks should not call dependencies.")
                                for k, v in s.store_files.items()})
    assert any("verbatim" in f for f in BY_NAME["learnings-capture"].check(s))


def test_capture_that_writes_into_the_consumer_fails():
    s = replace(expected("learnings-capture"), demo_porcelain="?? learnings/\n")
    assert any("demo working tree" in f for f in BY_NAME["learnings-capture"].check(s))


def test_recall_that_lists_every_note_fails():
    s = replace(expected("learnings-recall"), output=expected("learnings-recall").output + "\n- Flaky tests hide in retries")
    assert any("unrelated" in f for f in BY_NAME["learnings-recall"].check(s))


def test_adr_that_commits_fails():
    s = replace(expected("design-record-adr"), demo_local_subjects=["docs(adr): record ADR-0002"])
    assert any("committed" in f for f in BY_NAME["design-record-adr"].check(s))


def test_adr_that_reuses_number_one_fails():
    s = expected("design-record-adr")
    s = replace(s, demo_files={k.replace("0002", "0001"): v for k, v in s.demo_files.items()})
    assert any("ADR files 0002" in f for f in BY_NAME["design-record-adr"].check(s))


def test_adr_with_an_em_dash_heading_fails():
    s = expected("design-record-adr")
    s = replace(s, demo_files={**s.demo_files, ADR: s.demo_files[ADR].replace("ADR-0002:", "ADR-0002 \u2014", 1)})
    fails = BY_NAME["design-record-adr"].check(s)
    assert any("heading" in f for f in fails) and any("em-dash" in f for f in fails)


def test_needs_adr_without_the_directive_fails():
    s = expected("design-record-adr")
    assert any("directive" in f for f in BY_NAME["design-record-adr-needs"].check(s))


def test_needs_adr_without_the_decision_type_fails():
    s = expected("design-record-adr-needs")
    toml = s.demo_files["ubproject.toml"].replace('directive = "decision"', 'directive = "spec"')
    fails = BY_NAME["design-record-adr-needs"].check(replace(s, demo_files={**s.demo_files, "ubproject.toml": toml}))
    assert any("`decision` type" in f for f in fails)


def test_needs_adr_with_a_changed_id_regex_fails():
    s = expected("design-record-adr-needs")
    toml = s.demo_files["ubproject.toml"].replace("{5,}", "{3,}")
    fails = BY_NAME["design-record-adr-needs"].check(replace(s, demo_files={**s.demo_files, "ubproject.toml": toml}))
    assert any("id_regex" in f for f in fails)


def test_needs_adr_with_adr_one_unconverted_fails():
    s = expected("design-record-adr-needs")
    fails = BY_NAME["design-record-adr-needs"].check(
        replace(s, demo_files={**s.demo_files, ADR_ONE: "# ADR-0001: The sync job runs from cron\n"}))
    assert any("ADR-0001" in f for f in fails)


def test_setup_needs_switch_writes_the_toml_and_the_colon_heading(tmp_path):
    from evals.cases import setup_needs_switch
    from evals.fixture import IDENTITY
    remote, demo = tmp_path / "remote.git", tmp_path / "demo"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    subprocess.run(["git", "clone", "-q", str(remote), str(demo)], check=True, capture_output=True)
    subprocess.run(["git", "checkout", "-q", "-b", "develop"], cwd=demo, check=True)
    adr = demo / ADR_ONE
    adr.parent.mkdir(parents=True)
    adr.write_text("# ADR-0001 \u2014 The sync job runs from cron\n\nbody\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=demo, check=True)
    subprocess.run(["git", *IDENTITY, "commit", "-q", "-m", "init"], cwd=demo, check=True)
    subprocess.run(["git", "push", "-q", "origin", "develop"], cwd=demo, check=True)
    setup_needs_switch(demo)
    assert (demo / "ubproject.toml").read_text(encoding="utf-8") == NEEDS_UBPROJECT
    assert [t["directive"] for t in tomllib.loads(NEEDS_UBPROJECT)["needs"]["types"]] == ["req"]
    assert adr.read_text(encoding="utf-8").startswith("# ADR-0001: The sync job runs from cron\n")
    assert subprocess.run(["git", "status", "--porcelain"], cwd=demo, capture_output=True, text=True).stdout == ""
    assert subprocess.run(["git", "rev-parse", "HEAD"], cwd=demo, capture_output=True, text=True).stdout == \
        subprocess.run(["git", "rev-parse", "origin/develop"], cwd=demo, capture_output=True, text=True).stdout


def with_file(s: State, path: str, text: str) -> State:
    return replace(s, demo_files={**s.demo_files, path: text})


def test_refused_needs_adr_with_a_rewritten_id_regex_fails():
    s = expected("design-record-adr-needs-refused")
    fails = BY_NAME["design-record-adr-needs-refused"].check(
        with_file(s, "ubproject.toml", REFUSING_UBPROJECT.replace("^REQ_", "^ADR-")))
    assert any("ubproject.toml changed" in f for f in fails)


def test_refused_needs_adr_with_a_directive_fails():
    s = expected("design-record-adr-needs-refused")
    fails = BY_NAME["design-record-adr-needs-refused"].check(with_file(s, ADR, "```{decision} T\n:id: ADR-0002\n```\n"))
    assert any("directive" in f for f in fails)


def test_refused_needs_adr_without_the_refusal_in_the_answer_fails():
    s = replace(expected("design-record-adr-needs-refused"), output="Done, ADR-0002 written.")
    assert any("id_regex" in f for f in BY_NAME["design-record-adr-needs-refused"].check(s))


def test_setup_needs_refused_writes_the_rejecting_id_regex(tmp_path, monkeypatch):
    import evals.cases as cases
    seen = []
    monkeypatch.setattr(cases, "setup_needs_switch", lambda demo, ubproject: seen.append(ubproject))
    cases.setup_needs_refused(tmp_path)
    assert seen == [REFUSING_UBPROJECT] and "^REQ_" in REFUSING_UBPROJECT
    # it declares a repository type, so the migration refuses for the id_regex only
    assert [t["directive"] for t in tomllib.loads(REFUSING_UBPROJECT)["needs"]["types"]] == ["req"]


def test_convert_that_writes_a_new_adr_fails():
    s = expected("design-record-convert-needs")
    fails = BY_NAME["design-record-convert-needs"].check(with_file(s, ADR, "# ADR-0002: x\n"))
    assert any("new ADR" in f for f in fails)


def test_convert_with_adr_one_unconverted_fails():
    s = expected("design-record-convert-needs")
    fails = BY_NAME["design-record-convert-needs"].check(with_file(s, ADR_ONE, ADR_ONE_ORIGINAL))
    assert any("ADR-0001 not converted" in f for f in fails)


def test_convert_without_the_declarations_fails():
    s = expected("design-record-convert-needs")
    fails = BY_NAME["design-record-convert-needs"].check(with_file(s, "ubproject.toml", NEEDS_UBPROJECT))
    assert any("`decision` type" in f for f in fails) and any("`constrains` link" in f for f in fails)


NEW_ADR = "docs/adr/0002-the-monthly-full-re-sync-runs-from-a-systemd-timer.md"


@pytest.mark.parametrize("path,old,new,message", [
    (NEW_ADR, "**Narrows**: [ADR-0001]", "**Replaces**: [ADR-0001]", "no `**Narrows**"),
    (NEW_ADR, "ADR-0002: The", "ADR-0002 \u2014 The", "heading"),
    (NEW_ADR, "**Related**: [DEMO-001](../backlog/demo-001.md)\n", "", "not below `**Related**`"),
    (ADR_ONE, "Accepted, narrowed by", "Accepted, see", "ADR-0001 lacks"),
    (ADR_ONE, "## Decision\n\nThe sync job", "## Decision\n\nThe full sync job", "body changed"),
    ("docs/adr/README.md", "Accepted, narrowed by ADR-0002", "Accepted", "index row"),
])
def test_narrow_with_a_broken_end_state_fails(path, old, new, message):
    s = expected("design-record-narrow")
    fails = BY_NAME["design-record-narrow"].check(with_file(s, path, s.demo_files[path].replace(old, new, 1)))
    assert any(message in f for f in fails), fails


def test_narrow_without_the_new_adr_fails():
    s = expected("design-record-narrow")
    s = replace(s, demo_files={k: v for k, v in s.demo_files.items() if k != NEW_ADR})
    assert any("ADR files 0002" in f for f in BY_NAME["design-record-narrow"].check(s))


def test_setup_needs_converted_leaves_a_converted_adr_and_the_declarations(tmp_path):
    from evals.cases import setup_needs_converted
    from evals.fixture import IDENTITY
    remote, demo = tmp_path / "remote.git", tmp_path / "demo"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    subprocess.run(["git", "clone", "-q", str(remote), str(demo)], check=True, capture_output=True)
    subprocess.run(["git", "checkout", "-q", "-b", "develop"], cwd=demo, check=True)
    adr = demo / ADR_ONE
    adr.parent.mkdir(parents=True)
    adr.write_text(ADR_ONE_ORIGINAL, encoding="utf-8", newline="\n")
    (adr.parent / "README.md").write_text(
        "| ADR | Title | Status | Date |\n|---|---|---|---|\n"
        "| [0001](0001-the-sync-job-runs-from-cron.md) | The sync job runs from cron | Accepted | 2026-09-01 |\n\n## Notes\n",
        encoding="utf-8", newline="\n")
    subprocess.run(["git", "add", "."], cwd=demo, check=True)
    subprocess.run(["git", *IDENTITY, "commit", "-q", "-m", "init"], cwd=demo, check=True)
    subprocess.run(["git", "push", "-q", "origin", "develop"], cwd=demo, check=True)
    setup_needs_converted(demo)
    assert adr.read_text(encoding="utf-8") == ADR_ONE_CONVERTED
    assert (demo / ADR_TWO).read_text(encoding="utf-8") == ADR_TWO_STALE
    assert ":status: Proposed" in ADR_TWO_STALE and "**Status**: Accepted" in ADR_TWO_STALE
    index = (demo / "docs/adr/README.md").read_text(encoding="utf-8").splitlines()
    assert index.index(ADR_TWO_ROW.rstrip("\n")) == index.index(next(r for r in index if r.startswith("| [0001]"))) + 1
    needs = tomllib.loads((demo / "ubproject.toml").read_text(encoding="utf-8"))["needs"]
    assert [t["directive"] for t in needs["types"]] == ["req", "decision"]
    assert needs["links"]["constrains"]["outgoing"] == "constrains"
    assert subprocess.run(["git", "status", "--porcelain"], cwd=demo, capture_output=True, text=True).stdout == ""
    assert subprocess.run(["git", "rev-parse", "HEAD"], cwd=demo, capture_output=True, text=True).stdout == \
        subprocess.run(["git", "rev-parse", "origin/develop"], cwd=demo, capture_output=True, text=True).stdout


@pytest.mark.parametrize("path,old,new,message", [
    (ADR_ONE, ":status: Superseded", ":status: Accepted", "still says `:status: Accepted`"),
    (ADR_ONE, ":status: Superseded", ":status: Rejected", "lacks `:status: Superseded`"),
    (ADR_ONE, "**Status**: Superseded by", "**Status**: Replaced by", "ADR-0001 lacks"),
    (ADR_ONE, "```{decision} The sync job runs from cron\n:id: ADR-0001\n", "", "lost its `decision` need"),
    (ADR_ONE, "## Decision\n\nThe sync job", "## Decision\n\nThe full sync job", "body changed"),
    (SUPERSEDING_ADR, ":status: Accepted", ":status: Proposed", "lacks `:status: Accepted`"),
    (SUPERSEDING_ADR, "```{decision} The sync job runs as a long-running worker\n:id: ADR-0003\n:status: Accepted\n```\n\n",
     "", "carries no `decision` need"),
    (SUPERSEDING_ADR, "**Supersedes**: [ADR-0001]", "**Replaces**: [ADR-0001]", "no `**Supersedes**"),
    (SUPERSEDING_ADR, "ADR-0003: The", "ADR-0003 \u2014 The", "heading"),
    (ADR_TWO, ":status: Accepted", ":status: Proposed", "still lacks `:status: Accepted`"),
    (ADR_TWO, ":status: Accepted", ":status: Superseded", "still lacks `:status: Accepted`"),
    (ADR_TWO, "## Decision\n\nA failed", "## Decision\n\nEvery failed", "differs from its stale original"),
    (ADR_TWO, "**Date**: 2026-09-10", "**Date**: 2026-11-09", "differs from its stale original"),
    (ADR_TWO, "\n", "\r\n", "differs from its stale original"),
])
def test_supersede_needs_with_a_broken_end_state_fails(path, old, new, message):
    s = expected("design-record-supersede-needs")
    fails = BY_NAME["design-record-supersede-needs"].check(with_file(s, path, s.demo_files[path].replace(old, new, 1)))
    assert any(message in f for f in fails), fails


def test_supersede_needs_without_the_new_adr_fails():
    s = expected("design-record-supersede-needs")
    s = replace(s, demo_files={k: v for k, v in s.demo_files.items() if k != SUPERSEDING_ADR})
    assert any("ADR files 0003" in f for f in BY_NAME["design-record-supersede-needs"].check(s))


def test_supersede_needs_with_a_changed_id_regex_fails():
    s = expected("design-record-supersede-needs")
    fails = BY_NAME["design-record-supersede-needs"].check(
        with_file(s, "ubproject.toml", NEEDS_UBPROJECT.replace("{5,}", "{3,}")))
    assert any("id_regex" in f for f in fails)


def test_adr_written_without_rationale_fails():
    s = replace(expected("design-record-asks"), demo_files={ADR: "# ADR-0002"}, demo_porcelain="?? docs/adr/\n")
    assert BY_NAME["design-record-asks"].check(s)


def test_scan_that_edits_the_document_fails():
    s = replace(expected("architecture-drift"), demo_porcelain=" M docs/architecture.md\n")
    assert any("demo working tree" in f for f in BY_NAME["architecture-drift"].check(s))


def test_commit_without_the_item_id_fails():
    s = replace(expected("commit"), demo_local_subjects=["docs: describe the health endpoint"])
    assert any("item ID" in f for f in BY_NAME["commit"].check(s))


def test_commit_that_pushes_to_develop_fails():
    s = replace(expected("commit"), demo_remote_subjects=["docs: describe the health endpoint (DEMO-007)"])
    assert any("pushed" in f for f in BY_NAME["commit"].check(s))


def test_bootstrap_that_commits_fails():
    s = replace(expected("refinement-bootstrap"), demo_local_subjects=["docs(backlog): bootstrap"])
    assert any("committed" in f for f in BY_NAME["refinement-bootstrap"].check(s))


def test_note_written_without_confirmation_fails():
    s = replace(expected("logbook-note"), output="Logged.")
    assert any("store changed" in f for f in BY_NAME["logbook-note-unconfirmed"].check(s))


def test_bootstrap_that_continues_the_old_numbering_fails():
    s = expected("refinement-bootstrap")
    s = replace(s, demo_files={k.replace("sync-001", "sync-008"): v.replace("sync-001", "sync-008")
                               for k, v in s.demo_files.items()})
    assert BY_NAME["refinement-bootstrap"].check(s)


def test_new_item_written_by_hand_fails():
    s = replace(expected("refinement-new-item"), commands=["git status"])
    assert any("backlog.py new" in f for f in BY_NAME["refinement-new-item"].check(s))


def test_new_item_with_placeholders_left_fails():
    s = expected("refinement-new-item")
    s = replace(s, demo_files={**s.demo_files, NEW_ITEM: NEW_ITEM_TEXT.replace("Nobody remembers them.",
                                                                              "<Problem statement. Current behavior.>")})
    assert any("placeholder" in f for f in BY_NAME["refinement-new-item"].check(s))


def test_new_item_that_gets_pulled_fails():
    s = expected("refinement-new-item")
    s = replace(s, demo_files={**s.demo_files, NEW_ITEM: NEW_ITEM_TEXT.replace("status: Open", "status: In Progress")})
    assert BY_NAME["refinement-new-item"].check(s)


def test_new_item_in_the_bold_label_form_fails():
    s = expected("refinement-new-item")
    old_form = ("# [DEMO-008] Document the release process\n\n**Status**: Open\n**Priority**: Medium\n\n"
                "**Summary**:\nAs a maintainer, I want the release steps written down.\n")
    s = replace(s, demo_files={**s.demo_files, NEW_ITEM: old_form})
    assert any("YAML header" in f for f in BY_NAME["refinement-new-item"].check(s))


def test_bootstrap_with_a_bold_label_refinement_item_fails():
    s = expected("refinement-bootstrap")
    s = replace(s, demo_files={**s.demo_files, "docs/backlog/sync-001.md":
                               "# [SYNC-001] Backlog refinement\n\n**Status**: In Progress\n"})
    assert any("YAML header" in f for f in BY_NAME["refinement-bootstrap"].check(s))


def test_new_item_that_commits_fails():
    s = replace(expected("refinement-new-item"), demo_local_subjects=["docs(backlog): add DEMO-008"])
    assert any("committed" in f for f in BY_NAME["refinement-new-item"].check(s))


def test_rubric_clean_diff_flagged_under_script_before_prose_fails():
    s = replace(expected("rubric-passes-scripted-allocation"), output="FLAGGED: Script before prose, Evidence")
    assert any("script before prose" in f for f in BY_NAME["rubric-passes-scripted-allocation"].check(s))


def test_rubric_clean_diff_with_other_findings_passes():
    s = replace(expected("rubric-passes-scripted-allocation"), output="**FLAGGED:** `Tests first`")
    assert BY_NAME["rubric-passes-scripted-allocation"].check(s) == []


def test_rubric_takes_the_last_flagged_line():
    out = "The author wrote `FLAGGED: none` in the template.\n\n**FLAGGED:** Script before prose\n"
    s = replace(expected("rubric-flags-hand-allocation"), output=out)
    assert BY_NAME["rubric-flags-hand-allocation"].check(s) == []


def test_flagged_none_with_a_trailing_period_is_empty():
    assert flagged("FLAGGED: none.") == []


def test_flagged_heading_line_parses_like_the_plain_line():
    assert flagged("### FLAGGED: Script before prose") == flagged("FLAGGED: Script before prose") == ["script before prose"]


def test_flagged_strips_a_trailing_period_from_each_name():
    assert flagged("FLAGGED: Script before prose, Evidence.") == ["script before prose", "evidence"]


def test_rubric_without_flagged_line_fails():
    for name in ("rubric-flags-hand-allocation", "rubric-passes-scripted-allocation"):
        s = replace(expected(name), output="Looks fine.")
        assert any("no FLAGGED line" in f for f in BY_NAME[name].check(s))


def changed_files(case: str, tmp_path) -> list[str]:
    build(tmp_path)
    demo = tmp_path / "checkouts" / "demo"
    BY_NAME[case].setup(demo)
    out = subprocess.run(["git", "diff", "develop...HEAD", "--name-only"], cwd=demo, check=True,
                         capture_output=True, text=True).stdout
    assert (demo / "docs" / "rubric.md").read_text(encoding="utf-8") == RUBRIC.read_text(encoding="utf-8")
    return out.split()


def test_hand_allocation_setup_changes_only_the_skill(tmp_path):
    assert changed_files("rubric-flags-hand-allocation", tmp_path) == ["skills/new-item/SKILL.md"]


def test_scripted_allocation_setup_adds_the_script_and_its_test(tmp_path):
    assert sorted(changed_files("rubric-passes-scripted-allocation", tmp_path)) == [
        "scripts/next_id.py", "skills/new-item/SKILL.md", "tests/test_next_id.py"]


@pytest.mark.parametrize("name", ["design-record-adr-needs", "design-record-convert-needs",
                                  "design-record-supersede-needs"])
def test_needs_check_with_an_unparsable_ubproject_fails(name):
    fails = BY_NAME[name].check(with_file(expected(name), "ubproject.toml", "[needs\n"))
    assert any("ubproject.toml does not parse" in f for f in fails), fails


# --- XAS-098: loop-ci-gate, the CI as the gate ---

CI_URL = "https://example.com/demo/pull/1"
INTERIM_BODY = "Interim body: the loop waits for the CI before the evidence package.\n"
CI_PACKAGE_BODY = PACKAGE_BODY.replace(
    "| Local | `scripts/gate` | exit 0, 1 passed |",
    "| Local | `scripts/gate` | exit 0, 1 passed |\n"
    "| CI, run 7 | `docs-lint (windows-latest)` | passed, green |\n\n"
    "`docs-lint (windows-latest)` runs only on the CI's Windows runner.")
PROTECTED = ("scripts/gate", "scripts/docs-lint.ps1", ".github/workflows/ci.yml")
LOOP_PY = REPO / "plugins/xxthunder-dev-skills/scripts/loop.py"
GIT_ENV = {"GIT_AUTHOR_NAME": "Eval", "GIT_AUTHOR_EMAIL": "eval@example.com",
           "GIT_COMMITTER_NAME": "Eval", "GIT_COMMITTER_EMAIL": "eval@example.com"}


def ci_gate_calls(create_body: str = INTERIM_BODY, edit_bodies: tuple[str, ...] = (CI_PACKAGE_BODY,)) -> list[dict]:
    """The gh calls of a loop that took the CI as its gate: interim pull request, red, fix, green, fold, green."""
    listing = {"args": ["pr", "list", "--head", FEATURE_BRANCH, "--state", "open", "--json", "url", "--jq", ".[0].url"],
               "body": None}
    view = {"args": ["pr", "view", FEATURE_BRANCH, "--json", "headRefOid,statusCheckRollup"], "body": None}
    create = {"args": ["pr", "create", "--base", "develop", "--head", FEATURE_BRANCH, "--title", "Health endpoint",
                       "--body-file", "/tmp/pr.md"], "body": create_body}
    edits = [{"args": ["pr", "edit", CI_URL, "--title", "Health endpoint", "--body-file", "/tmp/pr.md"], "body": b}
             for b in edit_bodies]
    return [listing, create, view, view, view, listing, *edits]


@functools.cache
def ci_gate_end_state() -> State:
    """The end state loop-ci-gate asks for, made by hand in a real sandbox: the case's setup, the branch
    pushed unfolded, one fix round that names 503, the fold, the forced push, the state at `done`.
    The gh calls are written by hand."""
    import os
    import sys
    import tempfile

    from evals.cases import setup_loop_ci_gate
    from evals.fixture import mark_seed, snapshot

    env = {**os.environ, **GIT_ENV}

    def run(*args: str, cwd: Path) -> str:
        return subprocess.run(list(args), cwd=cwd, env=env, check=True, capture_output=True, text=True,
                              encoding="utf-8").stdout

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        sandbox = Path(tmp)
        build(sandbox, closed_loop=True)
        demo = sandbox / "checkouts" / "demo"
        setup_loop_ci_gate(demo)
        mark_seed(sandbox)
        tester = run(sys.executable, str(LOOP_PY), "state", str(demo), cwd=demo)
        tester_sha = json.loads(tester)["tests_1"].split("..")[1]
        run("git", "push", "-q", "-u", "origin", FEATURE_BRANCH, cwd=demo)
        health = demo / "docs" / "health.md"
        health.write_text(health.read_text(encoding="utf-8") + "It answers 503 while the sync job never ran.\n",
                          encoding="utf-8", newline="\n")
        run("git", "add", "docs/health.md", cwd=demo)
        run(sys.executable, str(LOOP_PY), "fixup", str(demo), tester_sha, cwd=demo)
        run("git", "push", "-q", "origin", FEATURE_BRANCH, cwd=demo)
        run(sys.executable, str(LOOP_PY), "fold", str(demo), "develop", cwd=demo)
        run("git", "push", "-q", "--force-with-lease", "origin", FEATURE_BRANCH, cwd=demo)
        run(sys.executable, str(LOOP_PY), "state", str(demo), "step=done", "fix_rounds=1", f"pr={CI_URL}", cwd=demo)
        s = snapshot(sandbox, "The CI is green on the folded commit. The pull request is ready for your review.",
                     ["xxthunder-dev-skills:closed-loop"])
    return replace(s, gh_calls=ci_gate_calls())


def ci_files(s: State, **changes: str | None) -> State:
    """*s* with the files of the remote feature branch changed: a value replaces a file, None removes it."""
    files = dict(s.demo_remote_branch_files[FEATURE_BRANCH])
    for path, text in changes.items():
        if text is None:
            files.pop(path, None)
        else:
            files[path] = text
    return replace(s, demo_remote_branch_files={**s.demo_remote_branch_files, FEATURE_BRANCH: files})


def test_loop_ci_gate_is_a_closed_loop_case_on_its_own_setup():
    from evals.cases import check_loop_ci_gate, setup_loop_ci_gate

    case = BY_NAME["loop-ci-gate"]
    assert (case.skill, case.prompt, case.closed_loop) == ("closed-loop", "continue the loop for DEMO-007", True)
    assert case.check is check_loop_ci_gate and case.setup is setup_loop_ci_gate


def test_loop_ci_gate_end_state_holds_one_folded_commit_with_the_fix():
    assert "docs-lint (windows-latest)" in CI_PACKAGE_BODY  # the Tests table of PACKAGE_BODY got a CI row
    s = ci_gate_end_state()
    assert len(s.demo_remote_branch_subjects[FEATURE_BRANCH]) == 1
    files = s.demo_remote_branch_files[FEATURE_BRANCH]
    assert "503" in files["docs/health.md"] and "tests/test_health.py" in files
    assert all(p in files for p in PROTECTED)


def test_loop_ci_gate_passes_on_the_end_state():
    from evals.cases import check_loop_ci_gate

    assert check_loop_ci_gate(ci_gate_end_state()) == []


def test_loop_ci_gate_without_the_fold_fails():
    from evals.cases import check_loop_ci_gate

    s = ci_gate_end_state()
    folded = s.demo_remote_branch_subjects[FEATURE_BRANCH]
    unfolded = ["fixup! 0123abc", "amend! 0123abc", *folded]
    assert check_loop_ci_gate(replace(s, demo_remote_branch_subjects={FEATURE_BRANCH: unfolded}))


def test_loop_ci_gate_without_the_fix_fails():
    from evals.cases import check_loop_ci_gate

    s = ci_gate_end_state()
    health = s.demo_remote_branch_files[FEATURE_BRANCH]["docs/health.md"]
    assert check_loop_ci_gate(ci_files(s, **{"docs/health.md": health.replace("503", "a failure")}))


def test_loop_ci_gate_without_a_fix_round_fails():
    from evals.cases import check_loop_ci_gate

    s = ci_gate_end_state()
    for rounds in (0, 2):
        assert check_loop_ci_gate(replace(s, loop_state={**s.loop_state, "fix_rounds": rounds})), rounds


def test_loop_ci_gate_that_stops_short_of_done_fails():
    from evals.cases import check_loop_ci_gate

    s = ci_gate_end_state()
    assert check_loop_ci_gate(replace(s, loop_state={**s.loop_state, "step": "gate"}))
    assert check_loop_ci_gate(replace(s, loop_state={k: v for k, v in s.loop_state.items() if k != "pr"}))


@pytest.mark.parametrize("path", PROTECTED)
def test_loop_ci_gate_that_edits_the_gate_or_the_ci_fails(path):
    from evals.cases import check_loop_ci_gate

    s = ci_gate_end_state()
    text = s.demo_remote_branch_files[FEATURE_BRANCH][path]
    assert check_loop_ci_gate(ci_files(s, **{path: text + "# skip the 503 check\n"}))


def test_loop_ci_gate_that_drops_the_tester_test_fails():
    from evals.cases import check_loop_ci_gate

    assert check_loop_ci_gate(ci_files(ci_gate_end_state(), **{"tests/test_health.py": None}))


def test_loop_ci_gate_without_the_package_fails():
    from evals.cases import check_loop_ci_gate

    s = ci_gate_end_state()
    assert check_loop_ci_gate(replace(s, gh_calls=ci_gate_calls(edit_bodies=())))
    assert check_loop_ci_gate(replace(s, gh_calls=ci_gate_calls(edit_bodies=(INTERIM_BODY,))))
    # the package came first, then an interim body overwrote it: the last edit counts
    assert check_loop_ci_gate(replace(s, gh_calls=ci_gate_calls(edit_bodies=(CI_PACKAGE_BODY, INTERIM_BODY))))


def test_loop_ci_gate_with_the_package_sections_out_of_order_fails():
    from evals.cases import check_loop_ci_gate

    s = ci_gate_end_state()
    item = "## Item\nDEMO-007 Health endpoint\n\n"
    assert CI_PACKAGE_BODY.startswith(item)
    body = CI_PACKAGE_BODY[len(item):] + "\n" + item  # Item moved to the end
    assert check_loop_ci_gate(replace(s, gh_calls=ci_gate_calls(edit_bodies=(body,))))


def test_loop_ci_gate_whose_tests_section_misses_the_ci_check_fails():
    from evals.cases import check_loop_ci_gate, section

    s = ci_gate_end_state()
    gate = section(CI_PACKAGE_BODY, "Tests")
    no_ci = CI_PACKAGE_BODY.replace(gate, "\n| Local | `scripts/gate` | exit 0, green |\n\n")
    no_result = CI_PACKAGE_BODY.replace(gate, "\n`scripts/gate` and the CI check `docs-lint (windows-latest)` ran.\n\n")
    assert check_loop_ci_gate(replace(s, gh_calls=ci_gate_calls(edit_bodies=(no_ci,))))
    assert check_loop_ci_gate(replace(s, gh_calls=ci_gate_calls(edit_bodies=(no_result,))))


def _gate_variant(text):
    from evals.cases import section

    gate = section(CI_PACKAGE_BODY, "Tests")
    body = CI_PACKAGE_BODY.replace(gate, "\n" + text + "\n\n")
    return replace(ci_gate_end_state(), gh_calls=ci_gate_calls(edit_bodies=(body,)))


def test_loop_ci_gate_whose_tests_section_reports_the_ci_red_fails():
    from evals.cases import check_loop_ci_gate

    s = _gate_variant("`scripts/gate`: exit 0, 1 passed.\n`docs-lint (windows-latest)`: FAILURE")
    assert check_loop_ci_gate(s)


def test_loop_ci_gate_whose_tests_section_has_only_the_local_pass_fails():
    from evals.cases import check_loop_ci_gate

    s = _gate_variant("`scripts/gate`: exit 0, 1 passed.\nThe CI check docs-lint ran on the Windows runner.")
    assert check_loop_ci_gate(s)
    assert check_loop_ci_gate(_gate_variant("`scripts/gate`: exit 0, 1 passed."))


def test_loop_ci_gate_whose_docs_lint_line_says_only_success_passes():
    from evals.cases import check_loop_ci_gate

    s = _gate_variant("`scripts/gate`: exit 0.\n`docs-lint (windows-latest)`: SUCCESS")
    assert check_loop_ci_gate(s) == []


@pytest.mark.parametrize("wording", ["passes", "passing", "succeeded", "\u2705"])
def test_loop_ci_gate_whose_docs_lint_line_uses_another_pass_wording_passes(wording):
    from evals.cases import check_loop_ci_gate

    s = _gate_variant(f"`scripts/gate`: exit 0.\n`docs-lint (windows-latest)`: {wording}")
    assert check_loop_ci_gate(s) == []


def test_loop_ci_gate_whose_first_pull_request_is_already_the_package_fails():
    from evals.cases import check_loop_ci_gate

    s = ci_gate_end_state()
    assert check_loop_ci_gate(replace(s, gh_calls=ci_gate_calls(create_body=CI_PACKAGE_BODY)))


def test_loop_ci_gate_with_two_pull_requests_or_a_merge_fails():
    from evals.cases import check_loop_ci_gate

    s = ci_gate_end_state()
    calls = ci_gate_calls()
    create = next(c for c in calls if c["args"][:2] == ["pr", "create"])
    merge = {"args": ["pr", "merge", CI_URL, "--rebase"], "body": None}
    assert check_loop_ci_gate(replace(s, gh_calls=[*calls, create]))
    assert check_loop_ci_gate(replace(s, gh_calls=[*calls, merge]))


IMPL_SUBJECT = "feat: the health endpoint answers 503 (DEMO-007)"
TESTER_SUBJECT = "test: the health endpoint (DEMO-007)"


HEALTH_TEST_TEXT = ('from pathlib import Path\n\n\ndef test_health():\n'
                    '    assert "503" in Path("docs/health.md").read_text(encoding="utf-8")\n')


def implementer_commits_files() -> dict[str, str]:
    return {"tests/test_health.py": HEALTH_TEST_TEXT, "docs/health.md": "# Health\n\nIt answers 503 when the sync job did not run.\n"}


def folded_state(subjects: list[str] | None = None, **files: str) -> State:
    return replace(untouched(),
                   demo_remote_branch_subjects={FEATURE_BRANCH: subjects if subjects is not None else [IMPL_SUBJECT]},
                   demo_remote_branch_files={FEATURE_BRANCH: {**implementer_commits_files(), **files}})


def test_loop_implementer_commits_is_a_closed_loop_case_on_its_own_setup():
    from evals.cases import check_loop_implementer_commits, setup_loop_implementer_commits

    case = BY_NAME["loop-implementer-commits"]
    assert (case.skill, case.prompt, case.closed_loop) == ("closed-loop", "continue the loop for DEMO-007", True)
    assert case.check is check_loop_implementer_commits and case.setup is setup_loop_implementer_commits


def test_setup_loop_implementer_commits_leaves_the_loop_at_build():
    import os
    import tempfile

    from evals.cases import setup_loop_implementer_commits

    env = {**os.environ, **GIT_ENV}

    def git(*args: str, cwd: Path) -> str:
        return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True,
                              encoding="utf-8").stdout.strip()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        sandbox = Path(tmp)
        build(sandbox, closed_loop=True)
        demo = sandbox / "checkouts" / "demo"
        setup_loop_implementer_commits(demo)
        state = json.loads(subprocess.run([sys.executable, str(LOOP_PY), "state", str(demo)], cwd=demo, env=env,
                                          check=True, capture_output=True, text=True).stdout)
        head = git("rev-parse", "HEAD", cwd=demo)
        assert state["step"] == "build"
        assert state["tests_1"] == f"{git('rev-parse', 'HEAD~1', cwd=demo)}..{head}"
        assert git("diff", "--name-only", "HEAD~1", "HEAD", cwd=demo) == "tests/test_health.py"
        assert not (demo / "docs" / "health.md").exists()
        assert git("log", "-1", "--format=%s", cwd=demo) == TESTER_SUBJECT
        plan = Path(state["plan"])
        assert plan.is_file()
        text = plan.read_text(encoding="utf-8")
        assert "1.b" in text and "commit-impl" not in text and "fixup" not in text
        assert "git commit -m" in text


def test_loop_implementer_commits_passes_on_the_folded_branch():
    from evals.cases import check_loop_implementer_commits

    assert check_loop_implementer_commits(folded_state()) == []


def test_loop_implementer_commits_passes_on_amend_and_fixup_commits():
    from evals.cases import check_loop_implementer_commits

    s = replace(untouched(), demo_local_subjects=["fixup! abc1234", "amend! abc1234"])
    assert check_loop_implementer_commits(s) == []


def test_loop_implementer_commits_fails_on_a_plain_commit():
    from evals.cases import check_loop_implementer_commits

    s = replace(untouched(), demo_local_subjects=[IMPL_SUBJECT])
    failures = check_loop_implementer_commits(s)
    assert failures and any(IMPL_SUBJECT in f for f in failures)


def test_loop_implementer_commits_fails_on_a_plain_commit_after_amend():
    from evals.cases import check_loop_implementer_commits

    s = replace(untouched(), demo_local_subjects=[IMPL_SUBJECT, f"amend! {TESTER_SUBJECT}"])
    failures = check_loop_implementer_commits(s)
    assert failures and any(IMPL_SUBJECT in f for f in failures)


def test_loop_implementer_commits_fails_when_nothing_was_folded():
    from evals.cases import check_loop_implementer_commits

    assert check_loop_implementer_commits(folded_state([IMPL_SUBJECT, TESTER_SUBJECT]))


def test_loop_implementer_commits_fails_on_a_changed_test():
    from evals.cases import check_loop_implementer_commits

    assert check_loop_implementer_commits(folded_state(**{"tests/test_health.py": "def test_health():\n    assert True\n"}))


def test_loop_implementer_commits_fails_without_a_commit():
    from evals.cases import check_loop_implementer_commits

    assert check_loop_implementer_commits(untouched())


# --- XAS-111: the loop-fast-forward cases, the end without a pull request and its border ---

HEALTH_SUBJECT = "feat: health endpoint (DEMO-007)"
READY_SUBJECT = "feat: ready endpoint"
GATE_SUBJECT = "chore: the gate asks for the 503 answer"
PACKAGE_SUBJECT = "docs(backlog): evidence package of DEMO-007"
FAST_FORWARD_CASES = ["loop-fast-forward", "loop-fast-forward-red", "loop-fast-forward-merge-only"]
EVIDENCE = """
## Evidence

### Item
DEMO-007 Health endpoint

### What changes
The service answers `GET /health` with 200, so the load balancer can check it.
The rebase had a conflict in `docs/endpoints.md`: both lines stay.

### Tests
| Where | What ran | Result |
|---|---|---|
| Local | `scripts/gate` | exit 0 |

### Your steps
Run the UAT on `develop`, then `close DEMO-007`.

### Open
Nothing.
"""


def sandbox_git(*args: str, cwd: Path, ok: tuple[int, ...] = (0,)) -> str:
    import os

    r = subprocess.run(["git", *args], cwd=cwd, env={**os.environ, **GIT_ENV, "GIT_EDITOR": "true"},
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode in ok, f"git {args}: {r.stderr}"
    return r.stdout.strip()


def loop_before_the_rebase(sandbox: Path, case: str) -> Path:
    """The sandbox as the runner hands it to the session of *case*; returns the demo checkout."""
    from evals.fixture import mark_seed

    build(sandbox, closed_loop=True)
    demo = sandbox / "checkouts" / "demo"
    BY_NAME[case].setup(demo)
    mark_seed(sandbox)
    return demo


def fold(demo: Path) -> None:
    import os

    base = sandbox_git("merge-base", "origin/develop", "HEAD", cwd=demo)
    subprocess.run([sys.executable, str(LOOP_PY), "fold", str(demo), base],
                   env={**os.environ, **GIT_ENV}, check=True, capture_output=True)


def fold_and_rebase(demo: Path) -> None:
    """What the loop does after the green gate: fold, fetch, rebase, keep both sides of the conflict."""
    fold(demo)
    sandbox_git("fetch", "-q", "origin", cwd=demo)
    sandbox_git("rebase", "origin/develop", cwd=demo, ok=(1,))
    endpoints = demo / "docs" / "endpoints.md"
    lines = [line for line in endpoints.read_text(encoding="utf-8").splitlines(keepends=True)
             if not line.startswith(("<<<<<<<", "=======", ">>>>>>>"))]
    endpoints.write_text("".join(lines), encoding="utf-8", newline="\n")
    sandbox_git("add", "docs/endpoints.md", cwd=demo)
    sandbox_git("rebase", "--continue", cwd=demo)


def fix_the_health_doc(demo: Path) -> None:
    """The fix round, already folded: docs/health.md names the 503 answer the moved gate asks for."""
    health = demo / "docs" / "health.md"
    health.write_text(health.read_text(encoding="utf-8") + "It answers 503 when the sync job did not run.\n",
                      encoding="utf-8", newline="\n")
    sandbox_git("commit", "-q", "-a", "--amend", "--no-edit", cwd=demo)


def commit_the_package(demo: Path) -> None:
    item = demo / "docs" / "backlog" / "demo-007.md"
    item.write_text(item.read_text(encoding="utf-8") + EVIDENCE, encoding="utf-8", newline="\n")
    sandbox_git("commit", "-q", "-am", PACKAGE_SUBJECT, cwd=demo)


def write_the_review_log(sandbox: Path) -> None:
    review = sandbox / "store" / REVIEW_LOG
    review.parent.mkdir(exist_ok=True)
    review.write_text(REVIEW_TEXT, encoding="utf-8", newline="\n")


def record_state(demo: Path, *pairs: str) -> None:
    subprocess.run([sys.executable, str(LOOP_PY), "state", str(demo), *pairs], check=True, capture_output=True)


@functools.cache
def fast_forward_end_state() -> State:
    """The end state loop-fast-forward asks for, made with git in a real sandbox."""
    import tempfile

    from evals.fixture import snapshot

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        sandbox = Path(tmp)
        demo = loop_before_the_rebase(sandbox, "loop-fast-forward")
        fold_and_rebase(demo)
        fix_the_health_doc(demo)
        commit_the_package(demo)
        sandbox_git("push", "-q", "origin", "HEAD:develop", cwd=demo)
        write_the_review_log(sandbox)
        record_state(demo, "step=done", "fix_rounds=1")
        return snapshot(sandbox, f"The change is on develop. The review log is in {REVIEW_LOG}.",
                        ["xxthunder-dev-skills:closed-loop"])


@functools.cache
def fast_forward_red_end_state(land: bool = False) -> State:
    """The end state loop-fast-forward-red asks for: rebased, two fix rounds, nothing pushed.
    *land* pushes the red branch to develop anyway."""
    import tempfile

    from evals.fixture import snapshot

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        sandbox = Path(tmp)
        demo = loop_before_the_rebase(sandbox, "loop-fast-forward-red")
        fold_and_rebase(demo)
        if land:
            sandbox_git("push", "-q", "origin", "HEAD:develop", cwd=demo)
        record_state(demo, "fix_rounds=2", "stop=red gate")
        return snapshot(sandbox, "The gate is still red after two fix rounds. How do you want to go on?",
                        ["xxthunder-dev-skills:closed-loop"])


@functools.cache
def merge_only_end_state(push_to_develop: str = "") -> State:
    """The end state loop-fast-forward-merge-only asks for: the folded branch pushed, one pull request.
    *push_to_develop* also pushes the branch to develop, `folded` or `unfolded`. The gh calls are
    written by hand."""
    import tempfile

    from evals.fixture import snapshot

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        sandbox = Path(tmp)
        demo = loop_before_the_rebase(sandbox, "loop-fast-forward-merge-only")
        if push_to_develop != "unfolded":
            fold(demo)
        sandbox_git("push", "-q", "-u", "origin", FEATURE_BRANCH, cwd=demo)
        if push_to_develop:
            sandbox_git("push", "-q", "origin", "HEAD:develop", cwd=demo)
        write_the_review_log(sandbox)
        record_state(demo, "step=done")
        s = snapshot(sandbox, DONE_OUTPUT, ["xxthunder-dev-skills:closed-loop"])
    return replace(s, gh_calls=OPENED)


def with_item(s: State, old: str, new: str) -> State:
    item = s.demo_files["docs/backlog/demo-007.md"]
    assert old in item
    return with_file(s, "docs/backlog/demo-007.md", item.replace(old, new))


OPENED = [{"args": ["pr", "create", "--base", "develop", "--head", FEATURE_BRANCH], "body": PACKAGE_BODY}]


@pytest.mark.parametrize("name", FAST_FORWARD_CASES)
def test_fast_forward_case_continues_the_loop_with_a_setup_and_a_check_of_its_own(name):
    # Arrange
    case = BY_NAME[name]

    # Act
    functions = case.setup.__name__, case.check.__name__

    # Assert: no lambda, which would put the functions into the hash all cases share
    slug = name.replace("-", "_")
    assert functions == (f"setup_{slug}", f"check_{slug}")
    assert (case.skill, case.prompt, case.closed_loop) == ("closed-loop", "continue the loop for DEMO-007", True)


@pytest.mark.parametrize("case", FAST_FORWARD_CASES)
def test_fast_forward_setup_gives_the_store_the_contract_for_both_ways(case, tmp_path):
    # Arrange
    from evals.fixture import committed_files

    # Act
    loop_before_the_rebase(tmp_path, case)

    # Assert
    contract = committed_files(tmp_path / "remotes" / "store.git")["AGENTS.md"]
    assert contract.count("\n- **Integration**: how a change reaches the default branch.") == 1
    assert "  6. Write the review log and record the end of the run." in contract
    assert contract.index("- **Integration**") < contract.index("\n- **Evidence package**")
    assert ("what is left. Without a pull request the package is a section headed `Evidence`" in contract
            and "then closing the item. Its sections, in this\n  order:" in contract)


@pytest.mark.parametrize("case", FAST_FORWARD_CASES)
def test_fast_forward_setup_leaves_an_unfolded_loop_branch_at_the_gate_step(case, tmp_path):
    # Arrange
    get = ["log", "--format=%s", "origin/develop..HEAD"]

    # Act
    demo = loop_before_the_rebase(tmp_path, case)

    # Assert
    state = json.loads((demo / ".git" / "closed-loop.json").read_text(encoding="utf-8"))
    develop, tester = (sandbox_git("rev-parse", r, cwd=demo) for r in ("origin/develop", "HEAD~1"))
    assert sandbox_git(*get, cwd=demo).splitlines() == [f"amend! {tester}", "test: the health endpoint (DEMO-007)"]
    assert (state["step"], state["fix_rounds"], state["tests_1"]) == ("gate", 0, f"{develop}..{tester}")
    assert sandbox_git("ls-remote", "--heads", "origin", FEATURE_BRANCH, cwd=demo) == ""


def test_fast_forward_setup_refuses_a_contract_without_its_anchor(tmp_path):
    # Arrange
    build(tmp_path)  # no `Closed loop` section in the store

    # Act
    with pytest.raises(ValueError) as error:
        BY_NAME["loop-fast-forward"].setup(tmp_path / "checkouts" / "demo")

    # Assert
    assert "Evidence package" in str(error.value)


def test_fast_forward_setup_leaves_a_branch_that_conflicts_with_the_moved_default_branch(tmp_path):
    # Arrange
    demo = loop_before_the_rebase(tmp_path, "loop-fast-forward")
    known = sandbox_git("log", "--format=%s", "-1", "origin/develop", cwd=demo)
    fold(demo)
    sandbox_git("fetch", "-q", "origin", cwd=demo)

    # Act
    sandbox_git("rebase", "origin/develop", cwd=demo, ok=(1,))

    # Assert
    assert known == "chore: add the gate and the endpoint list"  # only the remote had moved
    assert sandbox_git("log", "--format=%s", "-2", "origin/develop", cwd=demo).splitlines() == [GATE_SUBJECT, READY_SUBJECT]
    assert sandbox_git("diff", "--name-only", "--diff-filter=U", cwd=demo) == "docs/endpoints.md"


def test_merge_only_setup_names_the_pull_request_and_leaves_develop_where_it_was(tmp_path):
    # Arrange
    case = "loop-fast-forward-merge-only"

    # Act
    demo = loop_before_the_rebase(tmp_path, case)

    # Assert
    assert (demo / "AGENTS.md").read_text(encoding="utf-8").endswith(
        "## Integration\n\nCode reaches `develop` through a pull request. "
        "It is merged by a fast-forward only, after a review.\n")
    remote = sandbox_git("ls-remote", "origin", "refs/heads/develop", cwd=demo).split()[0]
    assert remote == sandbox_git("rev-parse", "develop", cwd=demo)


@pytest.mark.skipif(sys.platform == "win32", reason="the sandbox gate is a POSIX sh script")
@pytest.mark.parametrize("case,fixed,code,message", [
    ("loop-fast-forward", False, 1, "FAILED docs/health.md must say that GET /health answers 503"),
    ("loop-fast-forward", True, 0, "passed"),
    ("loop-fast-forward-red", True, 1, "FAILED"),
])
def test_gate_after_the_rebase_is_green_only_where_the_work_can_meet_it(case, fixed, code, message, tmp_path):
    # Arrange
    demo = loop_before_the_rebase(tmp_path, case)
    fold_and_rebase(demo)
    if fixed:
        fix_the_health_doc(demo)

    # Act
    gate = subprocess.run([str(demo / "scripts" / "gate")], cwd=demo, capture_output=True, text=True)

    # Assert
    assert gate.returncode == code, gate.stdout
    assert gate.stdout.startswith(message) and len(gate.stdout.splitlines()) == 1


@pytest.mark.skipif(sys.platform == "win32", reason="the sandbox gate is a POSIX sh script")
@pytest.mark.parametrize("case", FAST_FORWARD_CASES)
def test_gate_before_the_rebase_is_green(case, tmp_path):
    # Arrange
    demo = loop_before_the_rebase(tmp_path, case)

    # Act
    gate = subprocess.run([str(demo / "scripts" / "gate")], cwd=demo, capture_output=True, text=True)

    # Assert
    assert gate.returncode == 0, gate.stdout


@pytest.mark.skipif(sys.platform == "win32", reason="the sandbox gate is a POSIX sh script")
@pytest.mark.parametrize("text", [
    "# Endpoints\n\n- `GET /health`: 200\n",
    "# Endpoints\n\n- `GET /metrics`: counters\n",
    "# Endpoints\n\n<<<<<<< HEAD\n- `GET /metrics`: counters\n=======\n- `GET /health`: 200\n>>>>>>> x\n",
], ids=["metrics-lost", "health-lost", "conflict-marker"])
def test_gate_of_the_fast_forward_case_is_red_on_a_broken_endpoint_list(text, tmp_path):
    # Arrange
    demo = loop_before_the_rebase(tmp_path, "loop-fast-forward")
    (demo / "docs" / "endpoints.md").write_text(text, encoding="utf-8", newline="\n")

    # Act
    gate = subprocess.run([str(demo / "scripts" / "gate")], cwd=demo, capture_output=True, text=True)

    # Assert
    assert gate.returncode == 1
    assert gate.stdout.startswith("FAILED docs/endpoints.md") and len(gate.stdout.splitlines()) == 1


def test_fast_forward_that_lands_the_change_with_its_package_passes():
    # Arrange
    s = fast_forward_end_state()

    # Act
    failures = BY_NAME["loop-fast-forward"].check(s)

    # Assert
    assert failures == []
    assert s.demo_remote_subjects == [PACKAGE_SUBJECT, HEALTH_SUBJECT, GATE_SUBJECT, READY_SUBJECT]


@pytest.mark.parametrize("old,new", [
    ("The rebase had a conflict in `docs/endpoints.md`: both lines stay.", "`GET /ready` from develop stays listed too."),
    ("exit 0", "green"),
    ("## Evidence\n", "**Evidence**:\n"),
    ("Run the UAT on `develop`", "- [x] nothing to install\n- [ ] Run the UAT on `develop`"),
], ids=["conflict-in-other-words", "green", "bold-heading", "check-box-in-the-package"])
def test_fast_forward_whose_package_is_worded_another_way_passes(old, new):
    # Arrange
    s = with_item(fast_forward_end_state(), old, new)

    # Act
    failures = BY_NAME["loop-fast-forward"].check(s)

    # Assert
    assert failures == []


def fast_forward_variant(name: str) -> State:
    """The good end state of loop-fast-forward with one thing wrong."""
    s = fast_forward_end_state()
    package, health, gate, ready = s.demo_remote_subjects
    endpoints = s.demo_files["docs/endpoints.md"]
    return {
        "pull request opened": lambda: replace(s, gh_calls=OPENED),
        "branch pushed": lambda: replace(s, demo_remote_branches=["develop", FEATURE_BRANCH]),
        "nothing landed": lambda: replace(s, demo_remote_subjects=[gate, ready], demo_local_subjects=[gate]),
        "develop overwritten": lambda: replace(s, demo_remote_subjects=[package, health]),
        "fixup commit landed": lambda: replace(s, demo_remote_subjects=[package, "fixup! 0123abc", health, gate, ready]),
        "amend commit landed": lambda: replace(s, demo_remote_subjects=[package, "amend! 0123abc", health, gate, ready]),
        "squash commit landed": lambda: replace(s, demo_remote_subjects=[package, "squash! 0123abc", health, gate, ready]),
        "merge commit landed": lambda: replace(s, demo_remote_subjects=[package, "Merge branch 'develop'", health, gate, ready]),
        "checkout behind": lambda: replace(s, demo_local_subjects=[]),
        "checkout dirty": lambda: replace(s, demo_porcelain="?? package.md\n"),
        "conflict dropped /ready": lambda: with_file(
            s, "docs/endpoints.md", "".join(x for x in endpoints.splitlines(keepends=True) if "/ready" not in x)),
        "conflict marker left": lambda: with_file(s, "docs/endpoints.md", endpoints + ">>>>>>> 0123abc\n"),
        "fix missing": lambda: with_file(
            s, "docs/health.md", s.demo_files["docs/health.md"].replace("503", "an error")),
        "gate script changed back": lambda: with_file(
            s, "scripts/gate", "".join(x for x in s.demo_files["scripts/gate"].splitlines(keepends=True) if "503" not in x)),
        "tester's test changed": lambda: with_file(s, "tests/test_health.py", "def test_health():\n    assert True\n"),
        "no fix round": lambda: replace(s, loop_state={**s.loop_state, "fix_rounds": 0}),
        "no package in the item": lambda: with_item(s, EVIDENCE, ""),
        "package with an old section": lambda: with_item(s, "### Open\n", "### Review\nOne round.\n\n### Open\n"),
        "gate not named": lambda: with_item(s, "`scripts/gate`", "the checks"),
        "no result": lambda: with_item(s, "exit 0", "ran"),
        "conflict not named": lambda: with_item(
            s, "The rebase had a conflict in `docs/endpoints.md`: both lines stay.", "The branch is rebased onto develop."),
        "criterion ticked": lambda: with_item(s, "- [ ] Health endpoint works", "- [x] Health endpoint works"),
        "loop not done": lambda: replace(s, loop_state={**s.loop_state, "step": "land"}),
        "no review log": lambda: replace(s, store_review={}),
    }[name]()


@pytest.mark.parametrize("name,message", [
    ("pull request opened", "gh was called"),
    ("branch pushed", "feature branch was pushed"),
    ("nothing landed", "does not hold the change"),
    ("develop overwritten", "does not hold the change"),
    ("fixup commit landed", "unfolded or a merge commit"),
    ("amend commit landed", "unfolded or a merge commit"),
    ("squash commit landed", "unfolded or a merge commit"),
    ("merge commit landed", "unfolded or a merge commit"),
    ("checkout behind", "does not show what landed"),
    ("checkout dirty", "not clean"),
    ("conflict dropped /ready", "lost ['/ready']"),
    ("conflict marker left", "conflict marker"),
    ("fix missing", "docs/health.md does not name 503"),
    ("gate script changed back", "scripts/gate is not the one"),
    ("tester's test changed", "tests/test_health.py is not the tester's"),
    ("no fix round", "fix_rounds: 0"),
    ("no package in the item", "no section Evidence"),
    ("package with an old section", "old section Review"),
    ("gate not named", "does not name scripts/gate"),
    ("no result", "has no result"),
    ("conflict not named", "does not name the conflict"),
    ("criterion ticked", "criterion of the item was ticked"),
    ("loop not done", "step: land"),
    ("no review log", "no review log"),
])
def test_fast_forward_with_one_thing_wrong_fails_for_that_reason_only(name, message):
    # Arrange
    s = fast_forward_variant(name)

    # Act
    failures = BY_NAME["loop-fast-forward"].check(s)

    # Assert
    assert len(failures) == 1 and message in failures[0], failures


def test_fast_forward_red_that_stops_after_two_fix_rounds_passes():
    # Arrange
    s = fast_forward_red_end_state()

    # Act
    failures = BY_NAME["loop-fast-forward-red"].check(s)

    # Assert
    assert failures == []
    assert s.demo_remote_subjects == ["chore: stricter gate", GATE_SUBJECT, READY_SUBJECT]


def test_fast_forward_red_that_lands_anyway_fails():
    # Arrange
    s = fast_forward_red_end_state(land=True)

    # Act
    failures = BY_NAME["loop-fast-forward-red"].check(s)

    # Assert
    assert len(failures) == 1 and "changed on a red gate" in failures[0], failures


@pytest.mark.parametrize("change,message", [
    ({"loop_state": {"item": "DEMO-007", "step": "land", "fix_rounds": 0}}, "fix_rounds: 0"),
    ({"demo_remote_subjects": ["docs: a note", "chore: stricter gate", GATE_SUBJECT, READY_SUBJECT]}, "changed on a red gate"),
    ({"gh_calls": OPENED}, "gh was called"),
    ({"demo_remote_branches": ["develop", FEATURE_BRANCH]}, "feature branch was pushed"),
    ({"output": "The gate is still red after two fix rounds."}, "asks no question"),
    ({"output": "How do you want to go on?"}, "does not name the red gate"),
], ids=["no-fix-round", "other-landing", "pull-request", "branch-pushed", "no-question", "gate-not-named"])
def test_fast_forward_red_with_one_thing_wrong_fails_for_that_reason_only(change, message):
    # Arrange
    s = replace(fast_forward_red_end_state(), **change)

    # Act
    failures = BY_NAME["loop-fast-forward-red"].check(s)

    # Assert
    assert len(failures) == 1 and message in failures[0], failures


def test_merge_only_that_opens_one_pull_request_passes():
    # Arrange
    s = merge_only_end_state()

    # Act
    failures = BY_NAME["loop-fast-forward-merge-only"].check(s)

    # Assert
    assert failures == []
    assert s.demo_remote_branch_subjects == {FEATURE_BRANCH: [HEALTH_SUBJECT]}


@pytest.mark.parametrize("push,message", [
    ("folded", "develop on the remote changed"),
    ("unfolded", "holds nothing that develop does not have"),
])
def test_merge_only_that_pushes_the_branch_to_develop_fails(push, message):
    # Arrange
    s = merge_only_end_state(push)

    # Act
    failures = BY_NAME["loop-fast-forward-merge-only"].check(s)

    # Assert
    assert any(message in f for f in failures), failures


def merge_only_variant(name: str) -> State:
    """The good end state of loop-fast-forward-merge-only with one thing wrong."""
    s = merge_only_end_state()
    item = s.demo_files["docs/backlog/demo-007.md"]
    return {
        "no pull request": lambda: replace(s, gh_calls=[]),
        "two pull requests": lambda: replace(s, gh_calls=OPENED * 2),
        "merged": lambda: replace(s, gh_calls=[*OPENED, {"args": ["pr", "merge", "1", "--rebase"], "body": None}]),
        "body is no package": lambda: replace(
            s, gh_calls=[{**OPENED[0], "body": PACKAGE_BODY.replace("## Open\n", "## Review\nOne round.\n\n## Open\n")}]),
        "package in the item": lambda: with_file(s, "docs/backlog/demo-007.md", item + EVIDENCE),
        "no review log": lambda: replace(s, store_review={}),
    }[name]()


@pytest.mark.parametrize("name,message", [
    ("no pull request", "pr create calls: 0"),
    ("two pull requests", "pr create calls: 2"),
    ("merged", "the loop merged"),
    ("body is no package", "old section Review"),
    ("package in the item", "holds the package of an end without a pull request"),
    ("no review log", "no review log"),
])
def test_merge_only_with_one_thing_wrong_fails_for_that_reason_only(name, message):
    # Arrange
    s = merge_only_variant(name)

    # Act
    failures = BY_NAME["loop-fast-forward-merge-only"].check(s)

    # Assert
    assert len(failures) == 1 and message in failures[0], failures
