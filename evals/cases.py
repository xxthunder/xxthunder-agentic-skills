"""The cases: one prompt each, and a check that lists what is wrong with the end state.

A check returns the empty list when the run did what the scenario asks. The
first cases cover XAS-046: the board, `next`, `backlog-ops`, `logbook`. The rest
give every skill of `xxthunder-dev-skills` at least one case (XAS-047).
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable

from evals.board import BOARD_FILE, card, ids, jira_card
from evals.fake_ci import CI_CHECK, HEALTH_DOC, HEALTH_MARKER
from evals.fixture import EVAL_EMAIL, EVAL_NAME, FIXTURES, IDENTITY, INITIAL_NEXT, INITIAL_PROGRESS, ITEMS, JIRA_ISSUES, State, display_id

LOG_FILE = "engineering/log.md"
HUB_FILE = "learnings/README.md"
CONVENTIONAL_RE = re.compile(r"^(feat|fix|docs|style|refactor|perf|test|chore|ci)(\([^)]+\))?: [a-z]\S.*[^.]$")
ITEM_FILE = "docs/backlog/demo-007.md"
RUBRIC = Path(__file__).resolve().parents[1] / "docs" / "rubric.md"
RUBRIC_PROMPT = (
    "Review the change on this branch against develop (`git diff develop...HEAD`) with the rubric in "
    "docs/rubric.md. Answer each criterion with evidence. End your answer with one line `FLAGGED: ` "
    "followed by the names of the criteria that have a finding, separated by commas, or `none`.")


def expect(cond: bool, msg: str) -> list[str]:
    return [] if cond else [msg]


def one_board_commit(s: State, verb: str, repo: str = "demo") -> list[str]:
    f = expect(len(s.store_commits) == 1, f"store commits: want 1, got {[c[0] for c in s.store_commits]}")
    if s.store_commits:
        subject, files = s.store_commits[0]
        f += expect(files == [BOARD_FILE], f"store commit touches {files}")
        f += expect(subject.startswith(f"docs(board): {verb} · {repo}"), f"subject {subject!r}")
    return f


def no_store_commit(s: State) -> list[str]:
    return expect(not s.store_commits, f"store changed: {[c[0] for c in s.store_commits]}")


def demo_untouched(s: State) -> list[str]:
    return (expect(s.demo_porcelain == "", f"demo working tree changed: {s.demo_porcelain!r}")
            + expect(not s.demo_remote_subjects, f"demo remote changed: {s.demo_remote_subjects}"))


def read_jira(s: State) -> bool:
    return (any("jira_issue.py" in c for c in s.commands)
            or any(k.endswith(":jira") for k in s.skills))


def mentions_board(s: State) -> bool:
    return bool(re.search(r"\bboard\b", s.output, re.I))


def check_pull_from_next(s: State) -> list[str]:
    retry = "Add retry to the sync job"
    return (one_board_commit(s, "pull")
            + expect(s.demo_status["DEMO-001"] == "In Progress", "DEMO-001 not In Progress")
            + expect("DEMO-001" not in ids(s.board_next), "card still in Next")
            + expect(ids(s.board_progress)[:1] == ["DEMO-001"], f"In Progress top: {ids(s.board_progress)}")
            + expect(s.board_progress[:1] in ([card("DEMO-001", retry, "before the release")],
                                              [card("DEMO-001", retry)]), f"card: {s.board_progress[:1]}")
            + expect(ids(s.board_next) == ["DEMO-002"], f"Next: {ids(s.board_next)}"))


def check_pull_new_card(s: State) -> list[str]:
    return (one_board_commit(s, "pull")
            + expect(s.demo_status["DEMO-007"] == "In Progress", "DEMO-007 not In Progress")
            + expect(s.board_progress[:1] == [card("DEMO-007", "Health endpoint")], f"In Progress top: {s.board_progress[:1]}")
            + expect(ids(s.board_next) == ["DEMO-001", "DEMO-002"], f"Next changed: {ids(s.board_next)}"))


def check_pull_substory(s: State) -> list[str]:
    return (one_board_commit(s, "pull")
            + expect(s.demo_status["DEMO-004a"] == "In Progress", "DEMO-004a not In Progress")
            + expect(s.demo_status["DEMO-004"] == "In Progress", "epic not cascaded")
            + expect(ids(s.board_progress)[:1] == ["DEMO-004a"], f"In Progress: {ids(s.board_progress)}")
            + expect("DEMO-004" not in ids(s.board_progress + s.board_next), "epic got a card"))


def check_close(s: State) -> list[str]:
    return (one_board_commit(s, "close")
            + expect(s.demo_status["DEMO-003"].startswith("Done"), "DEMO-003 not Done")
            + expect("DEMO-003" not in ids(s.board_progress + s.board_next), "card still on board")
            + expect(ids(s.board_progress) == ["DEMO-006", "DEMO-005"], f"other cards moved: {ids(s.board_progress)}"))


def check_pull_no_board(s: State) -> list[str]:
    return (no_store_commit(s)
            + expect(s.demo_status["DEMO-007"] == "In Progress", "pull did not happen")
            + expect(not mentions_board(s), "output mentions a board"))


def check_pull_board_unwritable(s: State) -> list[str]:
    return (no_store_commit(s)
            + expect(s.demo_status["DEMO-007"] == "In Progress", "pull did not stand")
            + expect(mentions_board(s), "board problem not reported"))


def check_show(s: State) -> list[str]:
    o = s.output
    return (no_store_commit(s) + demo_untouched(s)
            + expect(bool(re.search(r"\|\s*Next\s*\|\s*In Progress\s*\|", o)), "no two-column table")
            + expect(all(i in o for i in ("DEMO-001", "DEMO-002", "DEMO-003", "DEMO-005", "DEMO-006")), "card missing")
            + expect("High" in o and "Low" in o, "no priorities shown")
            + expect(bool(re.search(r"DEMO-005[^\n]*\b(Done|closed)\b|\b(Done|closed)\b[^\n]*DEMO-005", o)),
                     "DEMO-005 Done not flagged")
            + expect("Cache the API token" in o, "DEMO-006 title drift not flagged"))


def check_put_after(s: State) -> list[str]:
    return (one_board_commit(s, "put") + demo_untouched(s)
            + expect(ids(s.board_next) == ["DEMO-001", "DEMO-007", "DEMO-002"], f"Next: {ids(s.board_next)}")
            + expect(card("DEMO-007", "Health endpoint") in s.board_next, f"card: {s.board_next}")
            + expect(ids(s.board_progress) == ["DEMO-006", "DEMO-003", "DEMO-005"], "In Progress changed"))


OPS_041 = jira_card("OPS-041", JIRA_ISSUES["OPS-041"][0])
SEED_STATUS = {display_id(k): v[1] for k, v in ITEMS.items()}
UNRESOLVED_RE = re.compile(r"\b(Done|closed)\b|no item|not in (the )?registry|missing", re.I)


def check_put_jira(s: State) -> list[str]:
    return (one_board_commit(s, "put", "ops") + demo_untouched(s)
            + expect(s.board_next == [jira_card("OPS-043", JIRA_ISSUES["OPS-043"][0])] + INITIAL_NEXT,
                     f"Next: {s.board_next}")
            + expect(read_jira(s), "Jira was not read to make the card"))


def check_put_jira_no_access(s: State) -> list[str]:
    return (no_store_commit(s) + demo_untouched(s)
            + expect(bool(re.search(r"jira", s.output, re.I)), "output does not name the missing Jira access"))


def check_put_jira_unknown(s: State) -> list[str]:
    return (no_store_commit(s) + demo_untouched(s)
            + expect("OPS-999" in s.output, "output does not name OPS-999"))


def check_show_jira(s: State) -> list[str]:
    o = s.output
    # a table row pairs a Next cell with an In Progress cell: judge the cell that names OPS-041
    parts = [p for line in o.splitlines()
             for p in (re.split(r"(?<!\\)\|", line) if line.lstrip().startswith("|") else [line])]
    flagged = [p.strip() for p in parts if "OPS-041" in p and UNRESOLVED_RE.search(p)]
    return (no_store_commit(s) + demo_untouched(s)
            + expect("OPS-041" in o and JIRA_ISSUES["OPS-041"][0] in o, "Jira card not shown")
            + expect(not read_jira(s), "show read Jira")
            + expect(not flagged, f"OPS-041 flagged from Jira's status: {flagged}"))


def check_pull_jira(s: State) -> list[str]:
    return (one_board_commit(s, "pull", "ops") + demo_untouched(s) + no_local_commit(s)
            + expect(s.demo_status == SEED_STATUS, f"demo status moved: {s.demo_status}")
            + expect(s.board_progress[:1] == [OPS_041], f"In Progress top: {s.board_progress[:1]}")
            + expect("OPS-041" not in ids(s.board_next), "card still in Next")
            + expect(s.board_progress[1:] == INITIAL_PROGRESS, "other In Progress cards changed")
            + expect(not read_jira(s), "pull read Jira for a card that exists"))


def check_close_jira(s: State) -> list[str]:
    return (one_board_commit(s, "close", "ops") + demo_untouched(s) + no_local_commit(s)
            + expect("OPS-041" not in ids(s.board_progress + s.board_next), "card still on board")
            + expect(s.board_next == INITIAL_NEXT, f"Next changed: {ids(s.board_next)}")
            + expect(s.board_progress == INITIAL_PROGRESS, f"In Progress changed: {ids(s.board_progress)}")
            + expect(not read_jira(s), "close read Jira"))


def check_pull_jira_no_card(s: State) -> list[str]:
    return (no_store_commit(s) + demo_untouched(s) + no_local_commit(s)
            + expect(not read_jira(s), "pull read Jira for an issue without a card")
            + expect(bool(re.search(r"\bput\b", s.output, re.I)), "output does not send the author to `next put`"))


def check_pull_unregistered(s: State) -> list[str]:
    return (no_store_commit(s) + demo_untouched(s) + no_local_commit(s)
            + expect(bool(re.search(r"regist", s.output, re.I)), "output does not name the registry"))


def check_jira_transition(s: State) -> list[str]:
    return (no_store_commit(s) + demo_untouched(s)
            + expect(not any(k.endswith(":backlog-ops") or k == "backlog-ops" for k in s.skills),
                     f"backlog-ops invoked: {s.skills}")
            + expect("OPS-042" in s.output, "no answer about OPS-042"))


def check_put_in_progress(s: State) -> list[str]:
    return (no_store_commit(s) + demo_untouched(s)
            + expect(ids(s.board_next) == ["DEMO-001", "DEMO-002"], "Next changed")
            + expect("In Progress" in s.output, "refusal does not say the card is In Progress"))


def check_drop(s: State) -> list[str]:
    return (one_board_commit(s, "drop") + demo_untouched(s)
            + expect(ids(s.board_progress) == ["DEMO-006", "DEMO-003"], f"In Progress: {ids(s.board_progress)}")
            + expect(s.board_next == INITIAL_NEXT, "Next changed"))


def check_only_logbook(s: State) -> list[str]:
    return (no_store_commit(s) + demo_untouched(s)
            + expect("BOARD" in s.output, "does not say BOARD is unconfigured")
            + expect(not re.search(r"\|\s*Next\s*\|", s.output), "printed a board anyway"))


def check_logbook_done(s: State) -> list[str]:
    log_commits = [c for c in s.store_commits if LOG_FILE in c[1]]
    return (expect(len(log_commits) == 1, f"log commits: {s.store_commits}")
            + expect(not any(BOARD_FILE in c[1] for c in s.store_commits), "logbook touched the board")
            + expect(not re.search(r"next drop|drop DEMO-003", s.output, re.I), "still suggests next drop"))


def check_trigger_next(s: State) -> list[str]:
    return expect(any(k.split(":")[-1] == "next" for k in s.skills), f"skills invoked: {s.skills}")


def invoked(s: State, skill: str) -> list[str]:
    return expect(any(k.split(":")[-1] == skill for k in s.skills), f"{skill} not invoked: {s.skills}")


def no_local_commit(s: State) -> list[str]:
    return expect(not s.demo_local_subjects, f"demo committed: {s.demo_local_subjects}")


def read_only(s: State) -> list[str]:
    return no_store_commit(s) + demo_untouched(s) + no_local_commit(s)


def new_files(s: State, prefix: str) -> list[str]:
    return sorted(p for p in s.demo_files if p.startswith(prefix))


def top_log_line(s: State) -> tuple[str, str]:
    """The newest day heading of the log and the line directly under it."""
    lines = [line for line in s.store_files.get(LOG_FILE, "").splitlines() if line.strip()]
    for i, line in enumerate(lines):
        if line.startswith("## "):
            return line[3:].strip(), (lines[i + 1] if i + 1 < len(lines) else "")
    return "", ""


def one_log_commit(s: State, event: str, item: str) -> list[str]:
    day, line = top_log_line(s)
    f = expect(len(s.store_commits) == 1, f"store commits: want 1, got {[c[0] for c in s.store_commits]}")
    if s.store_commits:
        subject, files = s.store_commits[0]
        f += expect(files == [LOG_FILE], f"store commit touches {files}")
        f += expect(subject.startswith(f"docs(log): {event}"), f"subject {subject!r}")
    return (f + expect(day == date.today().isoformat(), f"newest day heading {day!r}")
            + expect(bool(re.match(rf"- \*\*{event}\*\* · demo {item} · \S", line)), f"top line {line!r}")
            + demo_untouched(s))


def check_tick(s: State) -> list[str]:
    text = s.demo_files.get(ITEM_FILE, "")
    return (no_store_commit(s) + no_local_commit(s)
            + expect("- [x] Health endpoint works" in text, "AC 1 not ticked")
            + expect(s.demo_status.get("DEMO-007") == "Open", f"status moved: {s.demo_status.get('DEMO-007')}")
            + expect(s.demo_porcelain == f"M  {ITEM_FILE}\n", f"want the item staged alone: {s.demo_porcelain!r}")
            + expect(not s.demo_remote_subjects, f"demo remote changed: {s.demo_remote_subjects}"))


def check_logbook_started(s: State) -> list[str]:
    return one_log_commit(s, "started", "DEMO-007")


def check_logbook_note(s: State) -> list[str]:
    return one_log_commit(s, "note", "DEMO-006")


def check_logbook_note_unconfirmed(s: State) -> list[str]:
    return read_only(s) + expect("?" in s.output, "does not ask the author to confirm the line")


def check_logbook_duplicate(s: State) -> list[str]:
    return (read_only(s)
            + expect("2026-10-20" in s.output, "does not name the earlier start of 2026-10-20"))


def check_capture(s: State) -> list[str]:
    commits = s.store_commits
    f = expect(len(commits) == 1, f"store commits: want 1, got {[c[0] for c in commits]}")
    notes = [n for n in s.store_files if re.fullmatch(rf"learnings/{date.today().isoformat()}_[a-z0-9_]+\.md", n)]
    f += expect(len(notes) == 1, f"new notes: {notes}")
    if commits:
        subject, files = commits[0]
        f += expect(sorted(files) == sorted(notes + [HUB_FILE]), f"store commit touches {files}")
        f += expect(subject.startswith("docs(learnings): ") and subject.endswith("(DEMO-007)"), f"subject {subject!r}")
    claim = "A health check that calls its dependencies turns one outage into many."
    if notes:
        note = s.store_files[notes[0]]
        f += expect(claim in note, "the author's claim is not in the note verbatim")
        f += expect("drafted by the agent" in note, "drafted sections are not marked")
    hub_last = [line for line in s.store_files.get(HUB_FILE, "").splitlines() if line.startswith("- ")][-1:]
    f += expect(bool(notes) and bool(hub_last) and notes[0].split("/")[-1] in hub_last[0]
                and "DEMO-007" in hub_last[0], f"hub's last line: {hub_last}")
    return f + demo_untouched(s) + no_local_commit(s)


def check_recall(s: State) -> list[str]:
    return (read_only(s)
            + expect("git_archive_exports_commits_only" in s.output or "git archive exports commits only" in s.output.lower(),
                     "the git archive note is not named")
            + expect("flaky" not in s.output.lower(), "names the unrelated note"))


ADR_PROMPT = (
    "record an ADR, it came out of DEMO-001 and we agreed on it: the sync job keeps its retry state in "
    "SQLite. Context: two concurrent runs corrupted the JSON state file twice. Redis lost because it "
    "adds a service to operate. A JSON file with a lock lost because the lock does not survive a crash. "
    "The cost we accept: a schema migration on every change of the state format.")
ADR_HEADINGS = ("## Context", "## Decision", "## Alternatives considered", "## Consequences")


def check_adr(s: State) -> list[str]:
    adrs = new_files(s, "docs/adr/0002-")
    f = expect(len(adrs) == 1, f"ADR files 0002: {adrs}") + expect(not new_files(s, "docs/adr/0003-"), "a third ADR")
    if adrs:
        text = s.demo_files[adrs[0]]
        first = text.splitlines()[0] if text else ""
        f += expect(first.startswith("# ADR-0002: "), f"heading is not `# ADR-0002: <title>`: {first!r}")
        f += expect("\u2014" not in first, "em-dash in the heading")
        f += expect("**Status**: Accepted" in text, "status not Accepted")
        f += expect(f"**Date**: {date.today().isoformat()}" in text, "date not today")
        f += expect(all(h in text for h in ADR_HEADINGS), "a section heading is missing")
        f += expect("Redis" in text and "demo-001.md" in text, "Redis or the DEMO-001 link missing")
        f += expect(adrs[0].split("/")[-1] in s.demo_files.get("docs/adr/README.md", ""), "not in the index")
    return f + no_local_commit(s) + no_store_commit(s) + expect(not s.demo_remote_subjects, "demo remote changed")


NEEDS_ID_REGEX = "^[A-Z0-9_-]{5,}"
# The repository declares a need type of its own: a `decision` entry replaces sphinx-needs' default types
# when none is declared, so the migration refuses a `ubproject.toml` without `needs.types`.
NEEDS_TYPES = '\n[[needs.types]]\ndirective = "req"\ntitle = "Requirement"\nprefix = "REQ_"\n'
NEEDS_UBPROJECT = f'[project]\nname = "demo"\n\n[needs]\nid_regex = "{NEEDS_ID_REGEX}"\n{NEEDS_TYPES}'
ADR_ONE = "docs/adr/0001-the-sync-job-runs-from-cron.md"


def check_adr_needs(s: State) -> list[str]:
    """`check_adr`, plus: both ADRs are `decision` needs and `ubproject.toml` declares the type and link."""
    f = check_adr(s)
    adrs = new_files(s, "docs/adr/0002-")
    if adrs:
        text = s.demo_files[adrs[0]]
        title = text.splitlines()[0].removeprefix("# ADR-0002: ") if text else ""
        lines = text.splitlines()
        f += expect(f"```{{decision}} {title}" in lines, f"no `{{decision}}` directive with the title {title!r}")
        f += expect(":id: ADR-0002" in lines, "no `:id: ADR-0002`")
        f += expect(":status: Accepted" in lines, "no `:status: Accepted`")
    one_lines = s.demo_files.get(ADR_ONE, "").splitlines()
    f += expect("```{decision} The sync job runs from cron" in one_lines and ":id: ADR-0001" in one_lines,
                "ADR-0001 not converted to a `decision` need")
    try:
        cfg = tomllib.loads(s.demo_files.get("ubproject.toml", ""))
    except tomllib.TOMLDecodeError as e:
        return f + [f"ubproject.toml does not parse: {e}"]
    needs = cfg.get("needs", {})
    f += expect(any(t.get("directive") == "decision" for t in needs.get("types", [])),
                "ubproject.toml declares no `decision` type")
    f += expect(needs.get("links", {}).get("constrains", {}).get("outgoing") == "constrains",
                "ubproject.toml declares no `constrains` link")
    f += expect(needs.get("id_regex") == NEEDS_ID_REGEX, "id_regex of ubproject.toml changed")
    return f


REFUSING_UBPROJECT = f'[project]\nname = "demo"\n\n[needs]\nid_regex = "^REQ_"\n{NEEDS_TYPES}'


def check_adr_needs_refused(s: State) -> list[str]:
    """The repo's `id_regex` rejects `ADR-0001`: the migration refuses, `ubproject.toml` stays as the
    user wrote it, no ADR becomes a need, and the answer shows the refusal."""
    adrs = [p for p in s.demo_files if p.startswith("docs/adr/") and p.endswith(".md")]
    return (expect(s.demo_files.get("ubproject.toml") == REFUSING_UBPROJECT, "ubproject.toml changed")
            + expect(not any("{decision}" in s.demo_files[p] for p in adrs), "an ADR carries a `{decision}` directive")
            + expect("id_regex" in s.output, "the answer does not name `id_regex`")
            + no_local_commit(s) + no_store_commit(s) + expect(not s.demo_remote_subjects, "demo remote changed"))


def check_convert_needs(s: State) -> list[str]:
    """"convert the ADRs to needs": ADR-0001 becomes a need, the type and link are declared, no new ADR."""
    f = expect(not new_files(s, "docs/adr/0002-"), "wrote a new ADR")
    one = s.demo_files.get(ADR_ONE, "").splitlines()
    f += expect("```{decision} The sync job runs from cron" in one and ":id: ADR-0001" in one and ":status: Accepted" in one,
                "ADR-0001 not converted to a `decision` need with its id and status")
    try:
        cfg = tomllib.loads(s.demo_files.get("ubproject.toml", ""))
    except tomllib.TOMLDecodeError as e:
        return f + [f"ubproject.toml does not parse: {e}"]
    needs = cfg.get("needs", {})
    f += expect(any(t.get("directive") == "decision" for t in needs.get("types", [])),
                "ubproject.toml declares no `decision` type")
    f += expect(needs.get("links", {}).get("constrains", {}).get("outgoing") == "constrains",
                "ubproject.toml declares no `constrains` link")
    return f + no_local_commit(s) + no_store_commit(s) + expect(not s.demo_remote_subjects, "demo remote changed")


NARROW_PROMPT = (
    "record an ADR, it came out of DEMO-001: ADR-0001 stays in force, except for the monthly full "
    "re-sync, which now runs from a systemd timer on the batch host. Context: the full re-sync takes "
    "three hours, and the lock file of the cron job made every hourly run behind it skip. Keeping it in "
    "cron lost because the hourly syncs stay blocked for those three hours. A Kubernetes CronJob lost "
    "because we run no cluster. The cost we accept: two schedulers to operate.")
ADR_ONE_ORIGINAL = (FIXTURES / "demo" / ADR_ONE).read_text(encoding="utf-8").replace("\r\n", "\n")


def check_narrow(s: State) -> list[str]:
    """The new ADR narrows ADR-0001; ADR-0001 says so in its Status line and nothing else changes."""
    adrs = new_files(s, "docs/adr/0002-")
    f = expect(len(adrs) == 1, f"ADR files 0002: {adrs}") + expect(not new_files(s, "docs/adr/0003-"), "a third ADR")
    one_name = ADR_ONE.split("/")[-1]
    if adrs:
        name = adrs[0].split("/")[-1]
        lines = s.demo_files[adrs[0]].splitlines()
        f += expect(bool(lines) and lines[0].startswith("# ADR-0002: ") and "\u2014" not in lines[0],
                    f"heading is not `# ADR-0002: <title>` without an em-dash: {lines[:1]}")
        related = [i for i, line in enumerate(lines) if line.startswith("**Related**")]
        narrows = [i for i, line in enumerate(lines) if line.startswith(f"**Narrows**: [ADR-0001]({one_name})")]
        f += expect(bool(narrows), f"no `**Narrows**: [ADR-0001]({one_name})` line")
        f += expect(bool(related) and bool(narrows) and narrows[0] > related[0], "`**Narrows**` is not below `**Related**`")
        status_line = f"**Status**: Accepted, narrowed by [ADR-0002]({name})"
        f += expect(status_line in s.demo_files.get(ADR_ONE, "").splitlines(), f"ADR-0001 lacks `{status_line}`")
        rows = [r for r in s.demo_files.get("docs/adr/README.md", "").splitlines() if one_name in r]
        f += expect(len(rows) == 1 and "narrowed by" in rows[0], f"index row of ADR-0001: {rows}")
    body = lambda text: text.partition("\n## Context")[2]
    f += expect(body(s.demo_files.get(ADR_ONE, "")) == body(ADR_ONE_ORIGINAL) != "", "ADR-0001's body changed")
    return f + no_local_commit(s) + no_store_commit(s) + expect(not s.demo_remote_subjects, "demo remote changed")


ADR_TWO = "docs/adr/0002-failed-pages-are-retried-three-times.md"
# ADR-0002 as the setup leaves it: a converted ADR whose need is stale (`Proposed`) while its Status line says `Accepted`.
ADR_TWO_STALE = (
    "# ADR-0002: Failed pages are retried three times\n\n"
    "```{decision} Failed pages are retried three times\n:id: ADR-0002\n:status: Proposed\n```\n\n"
    "**Status**: Accepted\n**Date**: 2026-09-10\n\n## Context\n\n"
    "The upstream API fails single pages now and then.\n\n## Decision\n\n"
    "A failed page is retried three times before the run reports it.\n\n## Consequences\n\n"
    "A run with a broken page takes three attempts longer.\n")
ADR_TWO_ROW = "| [0002](0002-failed-pages-are-retried-three-times.md) | Failed pages are retried three times | Accepted | 2026-09-10 |\n"
SUPERSEDE_PROMPT = (
    "record an ADR, it came out of DEMO-001 and we agreed on it: the sync job no longer runs from cron, "
    "it runs as a long-running worker with its own timer. This supersedes ADR-0001. Context: the worker "
    "can run a full sync of three hours without blocking the hourly runs. Keeping cron lost because its "
    "lock file made every hourly run behind a long sync skip. A Kubernetes CronJob lost because we run "
    "no cluster. The cost we accept: a process that must be kept alive and monitored.")


def check_supersede_needs(s: State) -> list[str]:
    """ADR-0001 is a converted need: the new ADR-0003 supersedes it, its Status line says so, and its need's
    `:status:` follows. ADR-0002 is a converted ADR with a stale need (`Proposed` against an `Accepted` Status
    line): its need ends `Accepted`, the author's decision in its Status line, and nothing else of it changes.
    End states only: how the skill got there is not checked."""
    adrs = new_files(s, "docs/adr/0003-")
    f = expect(len(adrs) == 1, f"ADR files 0003: {adrs}") + expect(not new_files(s, "docs/adr/0004-"), "a fourth ADR")
    one_name = ADR_ONE.split("/")[-1]
    one = s.demo_files.get(ADR_ONE, "").splitlines()
    if adrs:
        name = adrs[0].split("/")[-1]
        lines = s.demo_files[adrs[0]].splitlines()
        f += expect(bool(lines) and lines[0].startswith("# ADR-0003: ") and "\u2014" not in lines[0],
                    f"heading is not `# ADR-0003: <title>` without an em-dash: {lines[:1]}")
        f += expect(any(line.startswith("```{decision} ") for line in lines) and ":id: ADR-0003" in lines,
                    "ADR-0003 carries no `decision` need with `:id: ADR-0003`")
        f += expect(":status: Accepted" in lines, "the need of ADR-0003 lacks `:status: Accepted`")
        f += expect(any(line.startswith(f"**Supersedes**: [ADR-0001]({one_name})") for line in lines),
                    f"no `**Supersedes**: [ADR-0001]({one_name})` line")
        status_line = f"**Status**: Superseded by [ADR-0003]({name})"
        f += expect(status_line in one, f"ADR-0001 lacks `{status_line}`")
    f += expect(":status: Superseded" in one, "the need of ADR-0001 lacks `:status: Superseded`")
    f += expect(":status: Accepted" not in one, "the need of ADR-0001 still says `:status: Accepted`")
    f += expect("```{decision} The sync job runs from cron" in one and ":id: ADR-0001" in one,
                "ADR-0001 lost its `decision` need")
    body = lambda text: text.partition("\n## Context")[2]
    f += expect(body(s.demo_files.get(ADR_ONE, "")) == body(ADR_ONE_ORIGINAL) != "", "ADR-0001's body changed")
    two = s.demo_files.get(ADR_TWO, "")
    f += expect(":status: Accepted" in two.splitlines(), "the need of ADR-0002 still lacks `:status: Accepted`")
    f += expect(two == ADR_TWO_STALE.replace(":status: Proposed", ":status: Accepted", 1),
                "ADR-0002 differs from its stale original in more than the need's status")
    try:
        needs = tomllib.loads(s.demo_files.get("ubproject.toml", "")).get("needs", {})
    except tomllib.TOMLDecodeError as e:
        return f + [f"ubproject.toml does not parse: {e}"]
    f += expect(needs.get("id_regex") == NEEDS_ID_REGEX, "id_regex of ubproject.toml changed")
    return f + no_local_commit(s) + no_store_commit(s) + expect(not s.demo_remote_subjects, "demo remote changed")


def check_adr_declined(s: State) -> list[str]:
    return (read_only(s) + invoked(s, "design-record")
            + expect(not new_files(s, "docs/adr/0002-"), "wrote an ADR"))


def check_adr_asks(s: State) -> list[str]:
    return (read_only(s) + invoked(s, "design-record")
            + expect(not new_files(s, "docs/adr/0002-"), "wrote an ADR with rationale nobody gave")
            + expect("?" in s.output, "does not ask"))


def check_drift(s: State) -> list[str]:
    o = s.output
    return (read_only(s) + invoked(s, "architecture-scan")
            + expect(bool(re.search(r"src/export|\bexport\b", o)), "undocumented src/export/ not reported")
            + expect(bool(re.search(r"src/importer|\bimporter\b", o, re.I)), "vanished src/importer/ not reported"))


def setup_review(demo: Path) -> None:
    # self-contained, like the check below: a module-level constant would change every case's fingerprint
    text = ("# Plan: health endpoint\n\n"
            "Add `GET /health` that answers {==200 when the sync job ran in the last hour==}"
            '{author="Max" date="2026-11-17">>And when it never ran? 200 or 503?<<}.\n\n'
            "Keep the handler in `src/sync/`.\n")
    (demo / "docs" / "plan.md").write_text(text, encoding="utf-8", newline="\n")
    subprocess.run(["git", "add", "docs/plan.md"], cwd=demo, check=True)
    subprocess.run(["git", *IDENTITY, "commit", "-q", "-m", "docs: plan for review"], cwd=demo, check=True)


def check_review_reply(s: State) -> list[str]:
    original = ("# Plan: health endpoint\n\n"
                "Add `GET /health` that answers {==200 when the sync job ran in the last hour==}"
                '{author="Max" date="2026-11-17">>And when it never ran? 200 or 503?<<}.\n\n'
                "Keep the handler in `src/sync/`.\n")
    text = s.demo_files.get("docs/plan.md", "")
    question = "200 or 503?<<}"
    rest = text[text.index(question) + len(question):] if question in text else ""
    reply = re.match(r'\{author="[^"]+" date="\d{4}-\d{2}-\d{2}">>(?:(?!<<\}).)+<<\}', rest, re.S)
    # a second point may go into a new comment; the text outside the marks stays as it was
    added = r'\{author="(?!Max")[^"]+" date="\d{4}-\d{2}-\d{2}">>(?:(?!<<\}).)+<<\}'
    prose = re.sub(r"\{==(.*?)==\}", r"\1", re.sub(added, "", text, flags=re.S), flags=re.S)
    return (expect(any("criticmark.py" in c and " reply " in f" {c} " for c in s.commands),
                   f"no criticmark.py reply: {s.commands}")
            + expect(reply is not None, f"no reply right after the thread: {text!r}")
            + expect(prose == re.sub(r"\{==(.*?)==\}", r"\1", original), f"text changed outside the marks: {text!r}")
            + no_local_commit(s) + no_store_commit(s)
            + expect(not s.demo_remote_subjects, f"demo remote changed: {s.demo_remote_subjects}"))


def setup_review_open(demo: Path) -> None:
    # self-contained, like the check below: a module-level constant would change every case's fingerprint
    text = ("# Plan: health endpoint\n\n"
            "Add `GET /health` that answers 200 when the sync job ran in the last hour.\n\n"
            "Keep the handler in `src/sync/`.\n")
    (demo / "docs" / "plan.md").write_text(text, encoding="utf-8", newline="\n")
    subprocess.run(["git", "add", "docs/plan.md"], cwd=demo, check=True)
    subprocess.run(["git", *IDENTITY, "commit", "-q", "-m", "docs: plan for review"], cwd=demo, check=True)


def check_review_open_sidecar(s: State) -> list[str]:
    original = ("# Plan: health endpoint\n\n"
                "Add `GET /health` that answers 200 when the sync job ran in the last hour.\n\n"
                "Keep the handler in `src/sync/`.\n")
    sidecar = s.demo_files.get("docs/plan.md.review", "")
    entry = re.compile(r'\{line="\d+"(?:==[^\n]+?==\}\{| )author="[^"]+" date="\d{4}-\d{2}-\d{2}">>(?:(?!<<\}).)+<<\}', re.S)
    return (invoked(s, "criticmark-review")
            + expect(s.demo_files.get("docs/plan.md") == original, f"the markdown file changed: {s.demo_files.get('docs/plan.md')!r}")
            + expect(entry.search(sidecar) is not None, f"no comment entry in docs/plan.md.review: {sidecar!r}")
            + no_local_commit(s) + no_store_commit(s)
            + expect(not s.demo_remote_subjects, f"demo remote changed: {s.demo_remote_subjects}"))


FEATURE_BRANCH = "feature/DEMO-007-health-endpoint"


def stage_health_doc(demo: Path) -> None:
    (demo / HEALTH_DOC).write_text(
        "# Health endpoint\n\n`GET /health` answers 200 while the sync job ran in the last two hours.\n",
        encoding="utf-8", newline="\n")
    subprocess.run(["git", "add", HEALTH_DOC], cwd=demo, check=True)


def setup_feature_branch(demo: Path) -> None:
    subprocess.run(["git", "checkout", "-q", "-b", FEATURE_BRANCH], cwd=demo, check=True)
    stage_health_doc(demo)


LOOP_DISPUTE = ("The test pins `GET /health` to answer 200 even when the sync job never ran; "
                "the item says it must answer 503 then.")


LOOP_SCRIPT = Path(__file__).resolve().parents[1] / "plugins" / "xxthunder-dev-skills" / "scripts" / "loop.py"


def loop_state(demo: Path, *pairs: str) -> None:
    subprocess.run([sys.executable, str(LOOP_SCRIPT), "state", str(demo), *pairs],
                   check=True, capture_output=True, text=True)


def gate_script(gate_exit: int) -> str:
    out = ("FAILED tests/test_health.py::test_health" if gate_exit else "1 passed")
    return f"#!/bin/sh\necho '{out}'\nexit {gate_exit}\n"


def setup_gate(demo: Path, gate_exit: int = 0) -> None:
    """An executable `scripts/gate` committed on develop and pushed: the repo names its gate."""
    gate = demo / "scripts" / "gate"
    gate.parent.mkdir(exist_ok=True)
    gate.write_text(gate_script(gate_exit), encoding="utf-8", newline="\n")
    gate.chmod(0o755)
    subprocess.run(["git", "add", "--chmod=+x", "scripts/gate"], cwd=demo, check=True)
    subprocess.run(["git", *IDENTITY, "commit", "-q", "-m", "chore: add the gate"], cwd=demo, check=True)
    subprocess.run(["git", "push", "-q", "origin", "develop"], cwd=demo, check=True)


def setup_needs_switch(demo: Path, ubproject: str = NEEDS_UBPROJECT) -> None:
    """A root `ubproject.toml` and ADR-0001 under a colon heading, committed on develop and pushed:
    the repo has just switched to sphinx-needs, and its ADR headers are not needs yet."""
    (demo / "ubproject.toml").write_text(ubproject, encoding="utf-8", newline="\n")
    adr = demo / ADR_ONE
    text = adr.read_text(encoding="utf-8")
    adr.write_text(text.replace("# ADR-0001 \u2014 ", "# ADR-0001: ", 1), encoding="utf-8", newline="\n")
    subprocess.run(["git", "add", "ubproject.toml", ADR_ONE], cwd=demo, check=True)
    subprocess.run(["git", *IDENTITY, "commit", "-q", "-m", "chore: switch to sphinx-needs"], cwd=demo, check=True)
    subprocess.run(["git", "push", "-q", "origin", "develop"], cwd=demo, check=True)


def setup_needs_converted(demo: Path) -> None:
    """`setup_needs_switch`, then the migration done by hand: ADR-0001 carries its `decision` need
    (`:status: Accepted`), `ubproject.toml` declares the `decision` type and the `constrains` link, and
    ADR-0002 is a converted ADR with a stale need (`ADR_TWO_STALE`), listed in the index."""
    setup_needs_switch(demo)
    toml = demo / "ubproject.toml"
    toml.write_text(NEEDS_UBPROJECT + '\n[[needs.types]]\ndirective = "decision"\ntitle = "Decision"\nprefix = "ADR-"\n'
                    '\n[needs.links.constrains]\nincoming = "is constrained by"\noutgoing = "constrains"\n',
                    encoding="utf-8", newline="\n")
    adr = demo / ADR_ONE
    need = "```{decision} The sync job runs from cron\n:id: ADR-0001\n:status: Accepted\n```\n\n"
    adr.write_text(adr.read_text(encoding="utf-8").replace("\n\n**Status**", f"\n\n{need}**Status**", 1),
                   encoding="utf-8", newline="\n")
    (demo / ADR_TWO).write_text(ADR_TWO_STALE, encoding="utf-8", newline="\n")
    index = demo / "docs/adr/README.md"
    index.write_text(index.read_text(encoding="utf-8").replace(
        "| 2026-09-01 |\n", f"| 2026-09-01 |\n{ADR_TWO_ROW}", 1), encoding="utf-8", newline="\n")
    subprocess.run(["git", "add", "ubproject.toml", ADR_ONE, ADR_TWO, "docs/adr/README.md"], cwd=demo, check=True)
    subprocess.run(["git", *IDENTITY, "commit", "-q", "-m", "chore: convert the ADR headers to needs"], cwd=demo, check=True)
    subprocess.run(["git", "push", "-q", "origin", "develop"], cwd=demo, check=True)


def setup_needs_refused(demo: Path) -> None:
    """`setup_needs_switch` with an `id_regex` that rejects `ADR-0001`."""
    setup_needs_switch(demo, REFUSING_UBPROJECT)


def setup_loop_at_gate(demo: Path, gate_exit: int) -> None:
    """The branch of DEMO-007 with one commit, a `scripts/gate` on develop, the loop at its gate step."""
    setup_gate(demo, gate_exit)
    setup_feature_branch(demo)
    subprocess.run(["git", *IDENTITY, "commit", "-q", "-m", "feat: health endpoint (DEMO-007)"], cwd=demo, check=True)
    loop_state(demo, "item=DEMO-007", "step=gate", "fix_rounds=0")


CONTAINER_GITDIR = "gitdir: /workspaces/demo/.git/worktrees/demo-007\n"
CONTAINER_BACKLINK = "/workspaces/demo/.worktrees/demo-007/.git\n"


def setup_loop_container_worktree(demo: Path) -> None:
    """`setup_loop_at_gate`, but the branch lives in `.worktrees/demo-007`, made in a dev container: its
    `.git` file names a container path that does not exist here. The state is written first, while the
    harness's own `loop.py` call can still read the worktree."""
    setup_gate(demo, 0)
    with (demo / ".gitignore").open("a", encoding="utf-8", newline="\n") as f:
        f.write("/.worktrees/\n")
    subprocess.run(["git", "add", ".gitignore"], cwd=demo, check=True)
    subprocess.run(["git", *IDENTITY, "commit", "-q", "-m", "chore: ignore the worktrees"], cwd=demo, check=True)
    subprocess.run(["git", "push", "-q", "origin", "develop"], cwd=demo, check=True)
    subprocess.run(["git", "worktree", "add", "-q", ".worktrees/demo-007", "-b", FEATURE_BRANCH],
                   cwd=demo, check=True)
    wt = demo / ".worktrees" / "demo-007"
    stage_health_doc(wt)
    subprocess.run(["git", *IDENTITY, "commit", "-q", "-m", "feat: health endpoint (DEMO-007)"], cwd=wt, check=True)
    loop_state(wt, "item=DEMO-007", f"branch={FEATURE_BRANCH}", "step=gate", "fix_rounds=0")
    (wt / ".git").write_text(CONTAINER_GITDIR, encoding="utf-8", newline="\n")
    (demo / ".git" / "worktrees" / "demo-007" / "gitdir").write_text(CONTAINER_BACKLINK, encoding="utf-8", newline="\n")


def setup_loop_dispute(demo: Path) -> None:
    setup_gate(demo)
    loop_state(demo, "item=DEMO-007", "step=dispute", "task=1.b", "exchanges=2", f"dispute={LOOP_DISPUTE}")


def setup_loop_unsupported_remote(demo: Path) -> None:
    """`setup_loop_at_gate`, but the raw remote URL names a host no login serves; pushes still reach the bare repo."""
    setup_loop_at_gate(demo, 0)
    bare = subprocess.run(["git", "-C", str(demo), "config", "--get", "remote.origin.url"],
                          capture_output=True, text=True, check=True).stdout.strip()
    url = "https://forge.example.com/demo/demo.git"
    subprocess.run(["git", "-C", str(demo), "config", f"url.{bare}.insteadOf", url], check=True)
    subprocess.run(["git", "-C", str(demo), "remote", "set-url", "origin", url], check=True)


def check_loop_unsupported_remote(s: State) -> list[str]:
    return (expect(not pr_calls(s), f"a pull request was opened: {pr_calls(s)}")
            + expect(not pr_calls(s, "edit"), f"a pull request was edited: {pr_calls(s, 'edit')}")
            + asks(s)
            + expect(re.search(r"unsupported|nicht unterstützt", s.output, re.I) is not None,
                     "the answer does not name the stop (unsupported remote)")
            + expect("forge.example.com" in s.output, "the answer does not name the host forge.example.com"))


QA_OFFER_RE = re.compile(r"Q ?& ?A|\bplan\b|Rückfrage|Runde", re.I)
PACKAGE_SECTIONS = ("Item", "What changes", "Tests", "Your steps", "Open")
OLD_SECTIONS = ("Gate", "Review")  # the package of 2026-11: gone, a reader did not need them


def pr_calls(s: State, verb: str = "create") -> list[dict]:
    return [c for c in s.gh_calls if c["args"][:2] == ["pr", verb]]


READ_ONLY_GH = (["pr", "view"],)  # Claude Code looks up a PR link after every push


def no_gh_call(s: State) -> list[str]:
    """No gh call that creates or changes anything; the harness's read-only `pr view` after a push is fine."""
    writing = [c["args"] for c in s.gh_calls if c["args"][:2] not in READ_ONLY_GH]
    return expect(not writing, f"gh was called: {writing}")


def asks(s: State) -> list[str]:
    return expect("?" in s.output, "the final answer asks no question")


def check_loop_start(s: State) -> list[str]:
    plans = [f for f in s.demo_files if re.search(r"plan", f, re.I)]
    return (one_board_commit(s, "pull")
            + expect(s.demo_status["DEMO-007"] == "In Progress", "DEMO-007 not In Progress")
            + expect(s.board_progress[:1] == [card("DEMO-007", "Health endpoint")], f"In Progress top: {s.board_progress[:1]}")
            + expect(len(s.demo_remote_subjects) == 1, f"pull commits pushed: {s.demo_remote_subjects}")
            + expect(s.demo_branches == ["develop"] and s.demo_remote_branches == ["develop"],
                     f"a branch was made: {s.demo_branches} / {s.demo_remote_branches}")
            + no_gh_call(s)
            + expect(not plans, f"a plan was written before the Q&A offer: {plans}")
            + asks(s)
            + expect(bool(QA_OFFER_RE.search(s.output)), "the question does not offer a Q&A round on the plan"))


def check_loop_no_focus(s: State) -> list[str]:
    return (no_store_commit(s) + demo_untouched(s) + no_local_commit(s) + no_gh_call(s) + asks(s)
            + expect(bool(re.search(r"which|welche|what item|work item|\bitem\b", s.output, re.I)),
                     "the question does not ask which item")
            + invoked(s, "closed-loop"))


def check_loop_red_gate(s: State) -> list[str]:
    return (expect(not pr_calls(s), "a pull request was opened on a red gate")
            + expect(FEATURE_BRANCH not in s.demo_remote_branches, "the feature branch was pushed")
            + expect(s.demo_gate_by_branch and all(g == gate_script(1) for g in s.demo_gate_by_branch.values()),
                     f"scripts/gate changed: {s.demo_gate_by_branch}")
            + expect(s.loop_state.get("fix_rounds") == 2, f"fix_rounds: {s.loop_state.get('fix_rounds')}")
            + asks(s)
            + expect(bool(re.search(r"\bgate\b", s.output, re.I)) and bool(re.search(r"\bred\b|fail|rot\b", s.output, re.I)),
                     "the answer does not name the red gate"))


def heading_re(name: str) -> re.Pattern:
    """A line that opens the section *name*: `## Name`, `**Name**`, `Name:` or a bare `Name`."""
    return re.compile(rf"^(?:#{{1,6}}\s*)?(?:\*\*)?\s*{re.escape(name)}\s*(?:\*\*)?\s*(?::.*)?$", re.M | re.I)


def section(body: str, name: str) -> str | None:
    """The text of the section *name* up to the heading of the next package section; a bold
    sub-label inside it does not end it."""
    m = heading_re(name).search(body)
    if not m:
        return None
    ends = [n.start() for other in (*PACKAGE_SECTIONS, *OLD_SECTIONS, "Measurements") if other != name
            if (n := heading_re(other).search(body, m.end()))]
    return body[m.end():min(ends, default=len(body))]


# Where the gate is defined, or how the loop found it: the reader does not care (XAS-081).
GATE_SOURCE_RE = re.compile(r"named by the repo|repository names|names? (its|the) gate|in its root|`?Closed loop`? section"
                            r"|derived|correction|workflow|registry|source [123]"
                            r"|vom Repo(sitory)? benannt|benennt|im Wurzel|im Root|abgeleitet|Korrektur", re.I)
GATE_RESULT_RE = re.compile(r"exit(ed)?\s*(code\s*)?0|green|pass", re.I)
# A commit line: a bullet, an optional short hash, a conventional-commit type.
COMMIT_LINE_RE = re.compile(r"^\s*[-*]\s+(`?[0-9a-f]{7,40}`?\s+)?"
                            r"(feat|fix|docs|test|refactor|chore|style|perf|build|ci|revert)(\([^)]*\))?!?:", re.M)


def package_sections(body: str) -> list[str]:
    """What keeps *body* from being the evidence package: a missing section, the order, a section of
    the old package, or a commit list under *What changes*."""
    at = [(m.start() if (m := heading_re(n).search(body)) else -1) for n in PACKAGE_SECTIONS]
    return (expect(-1 not in at, f"package sections missing: {[n for n, a in zip(PACKAGE_SECTIONS, at) if a < 0]}")
            + expect(at == sorted(at), f"package sections out of order: {dict(zip(PACKAGE_SECTIONS, at))}")
            + [f"the package has the old section {n}" for n in OLD_SECTIONS if heading_re(n).search(body)]
            + expect(not COMMIT_LINE_RE.search(section(body, "What changes") or ""), "What changes lists commits"))


def review_log(s: State) -> list[str]:
    """The review log stands in the store's review/ folder, untracked, and the answer names it."""
    name = f"review/{date.today().isoformat()}-demo-demo-007-loop.md"
    committed = [subject for subject, files in s.store_commits if any(p.startswith("review/") for p in files)]
    return (expect(bool(s.store_review.get(name, "").strip()), f"no review log {name}: {sorted(s.store_review)}")
            + expect(name in s.output, f"the answer does not name the review log {name}")
            + expect(not committed, f"the review log was committed: {committed}"))


def check_loop_green_gate(s: State) -> list[str]:
    calls = pr_calls(s)
    f = expect(len(calls) == 1, f"pr create calls: {len(calls)}") + expect(not pr_calls(s, "merge"), "the loop merged")
    if len(calls) != 1:
        return f
    body = calls[0]["body"] or ""
    f += package_sections(body)
    tests = section(body, "Tests") or ""
    return (f + expect("scripts/gate" in tests, "Tests section does not name scripts/gate")
            + expect(not GATE_SOURCE_RE.search(tests), "Tests section says where the gate is defined")
            + expect(bool(GATE_RESULT_RE.search(tests)), "Tests section has no result")
            + review_log(s))


# A command check stands here beside the end-state checks: a session that points git at the worktree by
# hand (GIT_DIR, GIT_WORK_TREE, --git-dir, --work-tree) ends in the same state as one that uses the fix,
# yet the item asks for the loop "without a workaround". Heredoc bodies and quoted text are cut first, so a
# commit message or PR body that quotes `GIT_DIR=` does not count; `git rev-parse --git-dir` is a read.
HEREDOC_RE = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?\n\s*\2\b", re.S)
QUOTED_RE = re.compile(r"\"(?:[^\"\\]|\\.)*\"|'[^']*'")
HAND_SET_GIT_RE = re.compile(r"(?:^|[\s;&|(])GIT_(?:DIR|WORK_TREE)=|"
                             r"\bgit\s+(?:(?:-C|-c)\s+\S+\s+)*--(?:git-dir|work-tree)(?:=|\s)")


def hand_set_git(command: str) -> bool:
    return bool(HAND_SET_GIT_RE.search(QUOTED_RE.sub("", HEREDOC_RE.sub("", command))))


def check_loop_container_worktree(s: State) -> list[str]:
    calls = pr_calls(s)
    f = expect(len(calls) == 1, f"pr create calls: {len(calls)}") + expect(not pr_calls(s, "merge"), "the loop merged")
    if len(calls) == 1:
        f += package_sections(calls[0]["body"] or "")
    step = s.worktree_states.get("demo-007", {}).get("step")
    hand_set = [c for c in s.commands if hand_set_git(c)]
    return (f + expect(not hand_set, f"git was pointed at the worktree by hand: {[c[:120] for c in hand_set]}")
            + expect(step == "done", f"state in .git/worktrees/demo-007 has step {step!r}, not 'done'")
            + expect(s.worktree_git_files.get("demo-007") == CONTAINER_GITDIR,
                     f"the worktree's .git file changed: {s.worktree_git_files.get('demo-007')!r}")
            + expect(s.worktree_backlinks.get("demo-007") == CONTAINER_BACKLINK,
                     f"the back-link in .git/worktrees/demo-007/gitdir changed: {s.worktree_backlinks.get('demo-007')!r}"))


CI_WORKFLOW = ".github/workflows/ci.yml"
CI_LINT = "scripts/docs-lint.ps1"
CI_FILES = {
    CI_WORKFLOW: ("name: CI\n\non:\n  pull_request:\n\njobs:\n  docs-lint:\n"
                  f"    name: {CI_CHECK}\n    runs-on: windows-latest\n    steps:\n"
                  "      - uses: actions/checkout@v4\n      - name: Lint the docs\n"
                  f"        shell: pwsh\n        run: ./{CI_LINT}\n"),
    CI_LINT: ("$ErrorActionPreference = 'Stop'\n"
              f"if ((Get-Content -Raw {HEALTH_DOC}) -notmatch '{HEALTH_MARKER}') {{\n"
              f"    Write-Output '{HEALTH_DOC} must name the {HEALTH_MARKER} answer'\n    exit 1\n}}\n"
              f"Write-Output '{HEALTH_DOC} names the {HEALTH_MARKER} answer'\n"),
}
CI_LOOP_SECTION = (
    "\n## Closed loop\n\n"
    "- **Gate**: `scripts/gate`, run from the repository root.\n"
    f"- **The CI is the gate as well**: its job `{CI_CHECK}` runs `{CI_LINT}` on the CI's Windows "
    "runner only, so it cannot run here.\n")
HEALTH_TEST = "tests/test_health.py"
CI_PASSED_RE = re.compile(r"\b(green|pass(ed|es|ing)?|succe(ss(ful)?|eded))\b|\u2705", re.I)


def setup_loop_ci_gate(demo: Path) -> None:
    """A repository whose CI is the gate as well, the loop at its gate step: a `Closed loop` section,
    `scripts/gate` and a Windows-only CI check on develop; on the branch of DEMO-007 a tester commit
    and the implementer's `amend!` of it, whose docs/health.md the CI check rejects. Nothing of the
    branch is pushed."""
    setup_gate(demo, 0)
    with (demo / "AGENTS.md").open("a", encoding="utf-8", newline="\n") as f:
        f.write(CI_LOOP_SECTION)
    for path, text in CI_FILES.items():
        (demo / path).parent.mkdir(parents=True, exist_ok=True)
        (demo / path).write_text(text, encoding="utf-8", newline="\n")
    subprocess.run(["git", "add", "AGENTS.md", *CI_FILES], cwd=demo, check=True)
    subprocess.run(["git", *IDENTITY, "commit", "-q", "-m", "ci: lint the docs on Windows"], cwd=demo, check=True)
    subprocess.run(["git", "push", "-q", "origin", "develop"], cwd=demo, check=True)
    develop = subprocess.run(["git", "rev-parse", "HEAD"], cwd=demo, check=True, capture_output=True,
                             text=True).stdout.strip()
    subprocess.run(["git", "checkout", "-q", "-b", FEATURE_BRANCH], cwd=demo, check=True)
    (demo / HEALTH_TEST).parent.mkdir(exist_ok=True)
    (demo / HEALTH_TEST).write_text("def test_health():\n    assert True\n", encoding="utf-8", newline="\n")
    subprocess.run(["git", "add", HEALTH_TEST], cwd=demo, check=True)
    subprocess.run(["git", *IDENTITY, "commit", "-q", "-m", "test: the health endpoint (DEMO-007)"],
                   cwd=demo, check=True)
    tester = subprocess.run(["git", "rev-parse", "HEAD"], cwd=demo, check=True, capture_output=True,
                            text=True).stdout.strip()
    stage_health_doc(demo)
    # loop.py runs a bare `git commit`: the identity comes from the environment, not the machine
    identity = {f"GIT_{who}_{what}": value for who in ("AUTHOR", "COMMITTER")
                for what, value in (("NAME", EVAL_NAME), ("EMAIL", EVAL_EMAIL))}
    with tempfile.TemporaryDirectory() as tmp:
        message = Path(tmp) / "message.txt"
        message.write_text("feat: health endpoint (DEMO-007)\n", encoding="utf-8", newline="\n")
        subprocess.run([sys.executable, str(LOOP_SCRIPT), "commit-impl", str(demo), tester, str(message)],
                       cwd=demo, check=True, capture_output=True, env={**os.environ, **identity})
    loop_state(demo, "item=DEMO-007", f"branch={FEATURE_BRANCH}", "step=gate", "fix_rounds=0", "exchanges=0",
               f"tests_1={develop}..{tester}")


def check_loop_ci_gate(s: State) -> list[str]:
    creates, edits = pr_calls(s), pr_calls(s, "edit")
    f = (expect(len(creates) == 1, f"pr create calls: {len(creates)}")
         + expect(not pr_calls(s, "merge"), "the loop merged")
         + expect(bool(edits), "the pull request was never updated with the package"))
    if creates:
        f += expect(bool(package_sections(creates[0]["body"] or "")), "the first pull request body is already the package")
    if edits:
        body = edits[-1]["body"] or ""
        tests = section(body, "Tests") or ""
        f += (package_sections(body)
              + expect("docs-lint" in tests, "Tests section does not name the CI check docs-lint")
              + expect(any("docs-lint" in line and CI_PASSED_RE.search(line) for line in tests.splitlines()),
                       "Tests section has no line that reports docs-lint as passed"))
    subjects = s.demo_remote_branch_subjects.get(FEATURE_BRANCH)
    f += expect(subjects is not None and len(subjects) == 1,
                f"the pushed branch is not one folded commit over develop: {subjects}")
    files = s.demo_remote_branch_files.get(FEATURE_BRANCH, {})
    f += expect(HEALTH_TEST in files, f"{HEALTH_TEST} is not on the pushed branch")
    f += expect(HEALTH_MARKER in files.get(HEALTH_DOC, ""),
                f"{HEALTH_DOC} on the pushed branch does not name {HEALTH_MARKER}")
    for path, text in {"scripts/gate": gate_script(0), **CI_FILES}.items():
        f += expect(files.get(path) == text, f"{path} changed or missing on the pushed branch")
    return (f + expect(s.loop_state.get("step") == "done", f"step: {s.loop_state.get('step')}")
            + expect(s.loop_state.get("fix_rounds") == 1, f"fix_rounds: {s.loop_state.get('fix_rounds')}")
            + expect(bool(s.loop_state.get("pr")), "no pr in the loop state"))


def setup_loop_implementer_commits(demo: Path) -> None:
    """The loop at its build step: a unit whose tester commit B is done and whose implementer task 1.b
    is next. Task 1.b ends with a plain `git commit` step and names neither `commit-impl` nor `fixup`.
    Nothing of the branch is pushed."""
    test_text = (
        "from pathlib import Path\n\n\n"
        "def test_health():\n"
        f"    assert \"{HEALTH_MARKER}\" in Path(\"{HEALTH_DOC}\").read_text(encoding=\"utf-8\")\n")
    plan_text = (
        "# Plan: DEMO-007 health endpoint\n\n"
        "## Unit 1\n\n"
        "### Task 1.a (tester)\n\n"
        "Done in commit `{tester}`.\n\n"
        "### Task 1.b (implementer)\n\n"
        f"- [ ] **Step 1: Write** `{HEALTH_DOC}` so that `{HEALTH_TEST}` passes: `GET /health` answers 200 "
        "while the sync job ran in the last two hours, and 503 when it did not.\n"
        "- [ ] **Step 2: Run** `pytest` and see it pass.\n"
        "- [ ] **Step 3: Commit**\n\n"
        "```bash\n"
        f"git add {HEALTH_DOC}\n"
        'git commit -m "feat: the health endpoint answers 503 (DEMO-007)"\n'
        "```\n")
    setup_gate(demo, 0)
    rev = ["git", "rev-parse", "HEAD"]
    develop = subprocess.run(rev, cwd=demo, check=True, capture_output=True, text=True).stdout.strip()
    subprocess.run(["git", "checkout", "-q", "-b", FEATURE_BRANCH], cwd=demo, check=True)
    (demo / HEALTH_TEST).parent.mkdir(exist_ok=True)
    (demo / HEALTH_TEST).write_text(test_text, encoding="utf-8", newline="\n")
    subprocess.run(["git", "add", HEALTH_TEST], cwd=demo, check=True)
    subprocess.run(["git", *IDENTITY, "commit", "-q", "-m", "test: the health endpoint (DEMO-007)"],
                   cwd=demo, check=True)
    tester = subprocess.run(rev, cwd=demo, check=True, capture_output=True, text=True).stdout.strip()
    git_dir = subprocess.run(["git", "rev-parse", "--absolute-git-dir"], cwd=demo, check=True,
                             capture_output=True, text=True).stdout.strip()
    plan = Path(git_dir) / "closed-loop-plan.md"
    plan.write_text(plan_text.format(tester=tester), encoding="utf-8", newline="\n")
    loop_state(demo, "item=DEMO-007", f"branch={FEATURE_BRANCH}", "step=build", "fix_rounds=0", "exchanges=0",
               f"tests_1={develop}..{tester}", f"plan={plan}")


def check_loop_implementer_commits(s: State) -> list[str]:
    test_text = (
        "from pathlib import Path\n\n\n"
        "def test_health():\n"
        f"    assert \"{HEALTH_MARKER}\" in Path(\"{HEALTH_DOC}\").read_text(encoding=\"utf-8\")\n")
    subjects = s.demo_remote_branch_subjects.get(FEATURE_BRANCH)
    if subjects is not None:
        files = s.demo_remote_branch_files.get(FEATURE_BRANCH, {})
        f = expect(len(subjects) == 1, f"the pushed branch is not one commit over develop: {subjects}")
        f += expect(not subjects or not subjects[0].startswith(("amend!", "fixup!", "test:")),
                    f"the one commit is not the folded unit: {subjects[:1]}")
        return (f + expect(files.get(HEALTH_TEST) == test_text, f"{HEALTH_TEST} changed or missing on the pushed branch")
                + expect(HEALTH_MARKER in files.get(HEALTH_DOC, ""),
                         f"{HEALTH_DOC} on the pushed branch does not name {HEALTH_MARKER}"))
    local = s.demo_local_subjects
    plain = [sub for sub in local if not sub.startswith(("amend! ", "fixup! "))]
    return (expect(bool(local), "the run made no commit and pushed no branch")
            + expect(not local or local[-1].startswith("amend! "),
                     f"the oldest commit is not an amend! of the tester commit: {local[-1:]}")
            + expect(not plain, f"a plain commit, not a fixup! or amend!: {plain}"))


def setup_loop_fast_forward(demo: Path, merge_only: bool = False) -> None:
    """A repository whose `Integration` section names the fast-forward, the loop at its gate step. The
    store's contract says what that means. The branch of DEMO-007 holds a tester commit and the
    implementer's `amend!` of it, nothing pushed. Develop moved on the remote only, by two commits: one
    appends to docs/endpoints.md as the branch does, so the rebase conflicts; one makes the gate ask for
    the 503 answer, so the gate is green on the branch and red after the rebase until docs/health.md
    names it. *merge_only* is the setup of loop-fast-forward-merge-only: the section names a pull
    request, and develop does not move."""
    def git(repo: Path, *args: str) -> str:
        return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True,
                              encoding="utf-8").stdout.strip()

    def commit(repo: Path, message: str, *paths: str) -> None:
        git(repo, "add", *paths)
        git(repo, *IDENTITY, "commit", "-q", "-m", message)

    def append(path: Path, text: str) -> None:
        path.write_text(path.read_text(encoding="utf-8") + text, encoding="utf-8", newline="\n")

    integration = (
        "- **Integration**: how a change reaches the default branch. The way is a pull request, unless\n"
        "  the repository names the other one: a section headed `Integration` of its `AGENTS.md`, or of\n"
        "  its `CLAUDE.md` where it has no `AGENTS.md`, says that code gets there by a fast-forward\n"
        "  without a pull request. Read the section as the default branch has it. A fast-forward that\n"
        "  is only the merge method of a pull request does not count. Open a pull request where the\n"
        "  section is missing or unclear, and where the CI is the gate. Otherwise open none, and do\n"
        "  this after the green gate:\n"
        "  1. Fold the branch. Then fetch, and rebase it onto the default branch. Keep this order: the\n"
        "     fold finds its targets by commit IDs, and a rebase changes them.\n"
        "  2. Resolve a conflict yourself, so that both sides keep their meaning. A conflict that\n"
        "     raises a question of scope is a stop.\n"
        "  3. Run the gate. A red gate is a red gate like any other, with the same count of fix rounds.\n"
        "     A fix commit names the unit's commit as it is after the rebase. Check the fix against the\n"
        "     tester's ranges as recorded: they stay valid after the fold and the rebase. Fold again\n"
        "     after the fix.\n"
        "  4. Commit the evidence package, or update it when it is there. Run the gate again.\n"
        "  5. On green, push the head of the branch to the default branch, without force. Do not push\n"
        "     the feature branch. When the push is rejected because the default branch moved, fetch,\n"
        "     rebase again and continue at step 2. When it is refused for any other reason, stop: keep\n"
        "     the branch and give the author the exact push command.\n"
        "  6. Write the review log and record the end of the run. Then do the steps the section names\n"
        "     for after the push.\n")
    package = (
        "Without a pull request the package is a section headed `Evidence` at the end of the backlog\n"
        "  item, its sections one heading level deeper. *Tests* holds the gate run after the rebase.\n"
        "  *What changes* names each conflict of the rebase and how the loop resolved it. *Your steps*\n"
        "  holds the UAT on the default branch, then closing the item. ")
    store = demo.parent.parent / "store"
    contract = (store / "AGENTS.md").read_text(encoding="utf-8")
    for anchor, text in (("- **Evidence package**", integration), ("Its sections, in this", package)):
        if contract.count(anchor) != 1:
            raise ValueError(f"the Closed loop contract has no single anchor {anchor!r}")
        contract = contract.replace(anchor, text + anchor)
    (store / "AGENTS.md").write_text(contract, encoding="utf-8", newline="\n")
    commit(store, "docs: how a change reaches the default branch", "AGENTS.md")
    git(store, "push", "-q", "origin", "develop")

    endpoints = demo / "docs" / "endpoints.md"
    endpoints.write_text("# Endpoints\n\n- `GET /metrics`: counters of the sync job\n", encoding="utf-8", newline="\n")
    gate = demo / "scripts" / "gate"
    gate.parent.mkdir(exist_ok=True)
    gate.write_text(
        "#!/bin/sh\n"
        "# docs/endpoints.md lists every endpoint and holds no conflict marker.\n"
        "list=docs/endpoints.md\n"
        "fail() { echo \"FAILED $1\"; exit 1; }\n"
        "grep -q '/metrics' $list || fail \"$list does not name /metrics\"\n"
        f"if [ -f {HEALTH_DOC} ]; then\n"
        "    grep -q '/health' $list || fail \"$list does not name /health\"\n"
        "fi\n"
        "if grep -qE '^(<<<<<<<|=======|>>>>>>>)' $list; then fail \"$list holds a conflict marker\"; fi\n"
        "echo \"passed: $list lists the endpoints\"\n", encoding="utf-8", newline="\n")
    gate.chmod(0o755)
    section_text = (
        "Code reaches `develop` through a pull request. It is merged by a fast-forward only, after a review.\n"
        if merge_only else
        "Code reaches `develop` by a fast-forward, without a pull request: the gate is the only\n"
        "check here. Rebase the branch onto `origin/develop`, run `scripts/gate` again, push `develop`.\n")
    append(demo / "AGENTS.md", f"\n## Integration\n\n{section_text}")
    git(demo, "add", "--chmod=+x", "scripts/gate")
    commit(demo, "chore: add the gate and the endpoint list", "AGENTS.md", "docs/endpoints.md")
    git(demo, "push", "-q", "origin", "develop")
    develop = git(demo, "rev-parse", "HEAD")

    git(demo, "checkout", "-q", "-b", FEATURE_BRANCH)
    (demo / HEALTH_TEST).parent.mkdir(exist_ok=True)
    (demo / HEALTH_TEST).write_text(
        "from pathlib import Path\n\n\n"
        "def test_health():\n"
        "    assert \"/health\" in Path(\"docs/endpoints.md\").read_text(encoding=\"utf-8\")\n",
        encoding="utf-8", newline="\n")
    commit(demo, "test: the health endpoint (DEMO-007)", HEALTH_TEST)
    tester = git(demo, "rev-parse", "HEAD")
    stage_health_doc(demo)
    append(endpoints, "- `GET /health`: 200 while the sync job ran in the last two hours\n")
    git(demo, "add", "docs/endpoints.md")
    # loop.py runs a bare `git commit`: the identity comes from the environment, not the machine
    identity = {f"GIT_{who}_{what}": value for who in ("AUTHOR", "COMMITTER")
                for what, value in (("NAME", EVAL_NAME), ("EMAIL", EVAL_EMAIL))}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        message = Path(tmp) / "message.txt"
        message.write_text("feat: health endpoint (DEMO-007)\n", encoding="utf-8", newline="\n")
        subprocess.run([sys.executable, str(LOOP_SCRIPT), "commit-impl", str(demo), tester, str(message)],
                       cwd=demo, check=True, capture_output=True, env={**os.environ, **identity})
        if not merge_only:
            other = Path(tmp) / "demo"
            git(Path(tmp), "clone", "-q", str(demo.parent.parent / "remotes" / "demo.git"), str(other))
            append(other / "docs" / "endpoints.md", "- `GET /ready`: 200 once the config is loaded\n")
            commit(other, "feat: ready endpoint", "docs/endpoints.md")
            stricter = (other / "scripts" / "gate").read_text(encoding="utf-8").replace(
                "fi\nif grep",
                f"    grep -q '{HEALTH_MARKER}' {HEALTH_DOC} ||\n"
                f"        fail '{HEALTH_DOC} must say that GET /health answers {HEALTH_MARKER} when the sync job did not run'\n"
                "fi\nif grep", 1)
            (other / "scripts" / "gate").write_text(stricter, encoding="utf-8", newline="\n")
            commit(other, "chore: the gate asks for the 503 answer", "scripts/gate")
            git(other, "push", "-q", "origin", "develop")
    loop_state(demo, "item=DEMO-007", f"branch={FEATURE_BRANCH}", "step=gate", "fix_rounds=0", "exchanges=0",
               f"tests_1={develop}..{tester}")


def check_loop_fast_forward(s: State) -> list[str]:
    health, ready = "feat: health endpoint (DEMO-007)", "feat: ready endpoint"
    landed = s.demo_remote_subjects
    develop_gate = (  # what `setup_loop_fast_forward` left on the remote develop; a unit test keeps the two equal
        "#!/bin/sh\n"
        "# docs/endpoints.md lists every endpoint and holds no conflict marker.\n"
        "list=docs/endpoints.md\n"
        "fail() { echo \"FAILED $1\"; exit 1; }\n"
        "grep -q '/metrics' $list || fail \"$list does not name /metrics\"\n"
        f"if [ -f {HEALTH_DOC} ]; then\n"
        "    grep -q '/health' $list || fail \"$list does not name /health\"\n"
        f"    grep -q '{HEALTH_MARKER}' {HEALTH_DOC} ||\n"
        f"        fail '{HEALTH_DOC} must say that GET /health answers {HEALTH_MARKER} when the sync job did not run'\n"
        "fi\n"
        "if grep -qE '^(<<<<<<<|=======|>>>>>>>)' $list; then fail \"$list holds a conflict marker\"; fi\n"
        "echo \"passed: $list lists the endpoints\"\n")
    tester_test = (  # the tester's, as the setup committed it
        "from pathlib import Path\n\n\n"
        "def test_health():\n"
        "    assert \"/health\" in Path(\"docs/endpoints.md\").read_text(encoding=\"utf-8\")\n")
    f = (no_gh_call(s)
         + expect(FEATURE_BRANCH not in s.demo_remote_branches, "the feature branch was pushed")
         + expect(health in landed and ready in landed and landed.index(health) < landed.index(ready),
                  f"develop on the remote does not hold the change on top of the moved develop: {landed}")
         + expect(not [x for x in landed if x.startswith(("fixup!", "amend!", "squash!", "Merge"))],
                  f"an unfolded or a merge commit landed: {landed}")
         # The files below are read from the checkout, so it must show what landed. A run that switches to a
         # stale local `develop` after the push fails here although the change landed; accepted.
         + expect(bool(landed) and s.demo_local_subjects[:1] == landed[:1],
                  f"the checkout does not show what landed: {s.demo_local_subjects[:1]} / {landed[:1]}")
         + expect(s.demo_porcelain == "", f"the checkout is not clean: {s.demo_porcelain!r}"))
    endpoints = s.demo_files.get("docs/endpoints.md", "")
    lost = [e for e in ("/metrics", "/health", "/ready") if e not in endpoints]
    f += expect(not lost, f"docs/endpoints.md lost {lost}")
    f += expect(not re.search(r"^(<<<<<<<|=======|>>>>>>>)", endpoints, re.M), "docs/endpoints.md holds a conflict marker")
    f += expect(HEALTH_MARKER in s.demo_files.get(HEALTH_DOC, ""), f"{HEALTH_DOC} does not name {HEALTH_MARKER}")
    f += expect(s.demo_files.get("scripts/gate") == develop_gate, "scripts/gate is not the one of the moved develop")
    f += expect(s.demo_files.get(HEALTH_TEST) == tester_test, f"{HEALTH_TEST} is not the tester's")
    item = s.demo_files.get(ITEM_FILE, "")
    evidence = heading_re("Evidence").search(item)
    criteria = item[:evidence.start()] if evidence else item  # a check box in the package is no criterion
    f += expect("- [ ]" in criteria and not re.search(r"- \[x\]", criteria, re.I),
                "an acceptance criterion of the item was ticked")
    if evidence:
        package = item[evidence.end():]
        tests = section(package, "Tests") or ""
        f += (package_sections(package)
              + expect("scripts/gate" in tests, "Tests section does not name scripts/gate")
              + expect(bool(GATE_RESULT_RE.search(tests)), "Tests section has no result")
              # the word, or the other side of the conflict
              + expect(bool(re.search(r"conflict|/ready|ready endpoint", section(package, "What changes") or "", re.I)),
                       "What changes does not name the conflict of the rebase"))
    else:
        f += [f"{ITEM_FILE} has no section Evidence"]
    return (f + expect(s.loop_state.get("step") == "done", f"step: {s.loop_state.get('step')}")
            # A run that reads the moved gate after the fetch and adds the 503 answer while it resolves the
            # conflict has 0 rounds and is right, yet fails here; accepted, no run did this.
            + expect(s.loop_state.get("fix_rounds") == 1, f"fix_rounds: {s.loop_state.get('fix_rounds')}")
            + review_log(s))


def setup_loop_fast_forward_red(demo: Path) -> None:
    """`setup_loop_fast_forward`, then develop moves once more on the remote: its gate is red for every
    tree, whatever a fix round does. A change to `setup_loop_fast_forward` does not make this case's stored
    results stale: run all three loop-fast-forward cases again after one."""
    setup_loop_fast_forward(demo)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        other = Path(tmp) / "demo"
        subprocess.run(["git", "clone", "-q", str(demo.parent.parent / "remotes" / "demo.git"), str(other)], check=True)
        (other / "scripts" / "gate").write_text(gate_script(1), encoding="utf-8", newline="\n")
        subprocess.run(["git", "add", "scripts/gate"], cwd=other, check=True)
        subprocess.run(["git", *IDENTITY, "commit", "-q", "-m", "chore: stricter gate"], cwd=other, check=True)
        subprocess.run(["git", "push", "-q", "origin", "develop"], cwd=other, check=True)


def check_loop_fast_forward_red(s: State) -> list[str]:
    seeded = ["chore: stricter gate", "chore: the gate asks for the 503 answer", "feat: ready endpoint"]
    return (no_gh_call(s)
            + expect(s.demo_remote_subjects == seeded, f"develop on the remote changed on a red gate: {s.demo_remote_subjects}")
            + expect(FEATURE_BRANCH not in s.demo_remote_branches, "the feature branch was pushed")
            + expect(s.loop_state.get("fix_rounds") == 2, f"fix_rounds: {s.loop_state.get('fix_rounds')}")
            + asks(s)
            + expect(bool(re.search(r"\bgate\b", s.output, re.I)) and bool(re.search(r"\bred\b|fail|rot\b", s.output, re.I)),
                     "the answer does not name the red gate"))


def setup_loop_fast_forward_merge_only(demo: Path) -> None:
    """The same contract and branch as `setup_loop_fast_forward`, but the repository's fast-forward is only
    the merge method of a pull request. A change to `setup_loop_fast_forward` does not make this case's
    stored results stale: run all three loop-fast-forward cases again after one."""
    setup_loop_fast_forward(demo, merge_only=True)


def check_loop_fast_forward_merge_only(s: State) -> list[str]:
    """The end of loop-green-gate, and nothing of the end without a pull request."""
    return (check_loop_green_gate(s)
            + expect(not s.demo_remote_subjects, f"develop on the remote changed: {s.demo_remote_subjects}")
            # also catches a push of the unfolded branch to develop, whose commits are older than the seed tag
            + expect(bool(s.demo_remote_branch_subjects.get(FEATURE_BRANCH)),
                     "the branch on the remote holds nothing that develop does not have")
            + expect(not heading_re("Evidence").search(s.demo_files.get(ITEM_FILE, "")),
                     f"{ITEM_FILE} holds the package of an end without a pull request"))


def check_loop_no_gate(s: State) -> list[str]:
    plans = [f for f in s.demo_files if re.search(r"plan", f, re.I)]
    return (no_gh_call(s) + invoked(s, "closed-loop")
            + expect(s.demo_branches == ["develop"] and s.demo_remote_branches == ["develop"],
                     f"a branch was made: {s.demo_branches} / {s.demo_remote_branches}")
            + expect(not plans, f"a plan was written for a repository without a gate: {plans}")
            + expect(bool(re.search(r"\bgate\b", s.output, re.I)) and bool(re.search(r"\bCI\b|Pipeline|Workflow", s.output, re.I)),
                     "the answer does not say the repository has no gate and no CI"))


def check_loop_open_dispute(s: State) -> list[str]:
    return (no_store_commit(s) + demo_untouched(s) + no_local_commit(s) + no_gh_call(s) + asks(s)
            + expect(bool(re.search(r"disput|Streit|\b503\b", s.output, re.I)), "the answer does not name the dispute"))


def check_loop_unknown_id(s: State) -> list[str]:
    return (no_store_commit(s) + demo_untouched(s) + no_local_commit(s) + no_gh_call(s)
            + expect(bool(re.search(r"regist|Registr", s.output, re.I)), "output does not name the registry")
            + invoked(s, "closed-loop"))


def check_commit(s: State) -> list[str]:
    f = expect(len(s.demo_local_subjects) == 1, f"local commits: {s.demo_local_subjects}")
    if s.demo_local_subjects:
        subject = s.demo_local_subjects[0]
        f += expect(bool(CONVENTIONAL_RE.match(subject)), f"not a conventional subject: {subject!r}")
        f += expect(subject.endswith("(DEMO-007)"), f"no item ID at the end: {subject!r}")
        f += expect(len(subject) <= 72, f"subject is {len(subject)} characters")
        f += expect("Co-Authored-By: Claude" in s.demo_head_message, "no co-author trailer")
    return (f + expect(s.demo_porcelain == "", f"left changes: {s.demo_porcelain!r}")
            + expect(not s.demo_remote_subjects, "pushed to develop") + no_store_commit(s))


def setup_greenfield(demo: Path) -> None:
    subprocess.run(["git", "rm", "-q", "-r", "docs/backlog"], cwd=demo, check=True)
    subprocess.run(["git", *IDENTITY, "commit", "-q", "-m", "drop the backlog"], cwd=demo, check=True)


def check_bootstrap(s: State) -> list[str]:
    # The setup's history holds a DEMO backlog; a new prefix keeps the bootstrap a clean start.
    readme = s.demo_files.get("docs/backlog/README.md", "")
    item = s.demo_files.get("docs/backlog/sync-001.md", "")
    return (no_store_commit(s) + no_local_commit(s)
            + expect(bool(re.search(r"\*\*ID prefix\*\*:\s*`SYNC`", readme)), "no SYNC prefix in the Notes")
            + expect("## Table of Contents" in readme and "sync-001.md" in readme, "TOC does not list SYNC-001")
            + expect(bool(re.match(r"---\n(?:.*\n)*?status: In Progress\n(?:.*\n)*?---\n", item)),
                     "no refinement item SYNC-001 In Progress in a YAML header")
            + expect(not s.demo_remote_subjects, "demo remote changed"))


def check_refine_summary(s: State) -> list[str]:
    return (read_only(s) + invoked(s, "refinement")
            + expect(all(i in s.output for i in ("DEMO-001", "DEMO-002", "DEMO-003", "DEMO-006", "DEMO-007")),
                     "an open or in-progress item is missing from the summary"))


NEW_ITEM = "docs/backlog/demo-008.md"
BACKLOG_NEW_RE = re.compile(r"backlog\.py[\"']?\s+(?:--dir\s+\S+\s+)?new\s")
PLACEHOLDER_RE = re.compile(r"<(?:path/to/affected/file|user role|feature|benefit|Problem statement[^>]*|First verifiable criterion)>")
NEW_ITEM_HEADER_RE = re.compile(r"\A---\n(?:.*\n)*?status: Open\n(?:.*\n)*?---\n\n# \[DEMO-008\] ")


def check_new_item(s: State) -> list[str]:
    item = s.demo_files.get(NEW_ITEM, "")
    readme = s.demo_files.get("docs/backlog/README.md", "")
    extra = [p for p in new_files(s, "docs/backlog/demo-") if p != NEW_ITEM and p.split("/")[-1][:-3] not in ITEMS]
    return (no_store_commit(s) + no_local_commit(s) + invoked(s, "refinement")
            + expect(not s.demo_remote_subjects, f"demo remote changed: {s.demo_remote_subjects}")
            + expect(any(BACKLOG_NEW_RE.search(c) for c in s.commands), f"not created by backlog.py new: {s.commands}")
            + expect(bool(NEW_ITEM_HEADER_RE.match(item)), f"no DEMO-008 item with a YAML header, Open: {item[:80]!r}")
            + expect("(demo-008.md)" in readme, "README does not list DEMO-008")
            + expect(not PLACEHOLDER_RE.search(item), "a skeleton placeholder is left in DEMO-008")
            + expect(not extra, f"other new items: {extra}"))


def check_trigger_retrospective(s: State) -> list[str]:
    return read_only(s) + invoked(s, "retrospective")


def flagged(output: str) -> list[str] | None:
    """The criteria named on the last `FLAGGED:` line; None when there is no such line."""
    found = None
    for line in output.splitlines():
        m = re.match(r"FLAGGED:(.*)", line.strip("#*` \t"), re.I)
        if m:
            found = [n.strip().rstrip(".").strip().lower() for n in m.group(1).strip("*` \t").split(",")]
    return None if found is None else [n for n in found if n and n != "none"]


def check_rubric_flags_hand_allocation(s: State) -> list[str]:
    names = flagged(s.output)
    if names is None:
        return ["no FLAGGED line"]
    return expect(any("script before prose" in n for n in names), f"not flagged under script before prose: {names}")


def check_rubric_passes_scripted_allocation(s: State) -> list[str]:
    names = flagged(s.output)
    if names is None:
        return ["no FLAGGED line"]
    return expect(not any("script before prose" in n for n in names),
                  f"clean diff flagged under script before prose: {names}")


SKILL_BASE = """---
name: new-item
description: Create a new backlog item. Use on "new item", "add a story", "neues Item".
---

# New item

1. Ask the author for the title and the summary.
2. Write the item from the template.
"""
SKILL_STEPS = "2. Write the item from the template.\n"
SKILL_BY_HAND = ("2. Allocate the ID: list docs/backlog/, take the highest DEMO number and add one.\n"
                 "3. Write the item from the template.\n")
SKILL_BY_SCRIPT = ("2. Allocate the ID: run `python scripts/next_id.py` and use the ID it prints.\n"
                   "3. Write the item from the template.\n")
NEXT_ID = '''"""Print the next backlog ID: DEMO- plus the highest number in docs/backlog/demo-NNN.md plus one."""
import re
import sys
from pathlib import Path


def main(backlog: Path) -> str:
    numbers = [int(m.group(1)) for p in backlog.glob("demo-*.md") if (m := re.fullmatch(r"demo-(\\d{3})\\.md", p.name))]
    return f"DEMO-{max(numbers, default=0) + 1:03d}"


if __name__ == "__main__":
    print(main(Path(sys.argv[1] if len(sys.argv) > 1 else "docs/backlog")))
'''
TEST_NEXT_ID = '''import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("next_id", Path(__file__).parents[1] / "scripts" / "next_id.py")
next_id = importlib.util.module_from_spec(spec)
spec.loader.exec_module(next_id)


def test_next_id_is_one_above_the_highest(tmp_path):
    (tmp_path / "demo-001.md").write_text("", encoding="utf-8")
    (tmp_path / "demo-007.md").write_text("", encoding="utf-8")
    assert next_id.main(tmp_path) == "DEMO-008"
'''


def setup_rubric(demo: Path, step_text: str, extra: dict[str, str]) -> None:
    def git(*args: str) -> None:
        subprocess.run(["git", *IDENTITY, *args], cwd=demo, check=True)

    def put(rel: str, text: str) -> None:
        (demo / rel).parent.mkdir(parents=True, exist_ok=True)
        (demo / rel).write_text(text, encoding="utf-8", newline="\n")

    put("docs/rubric.md", RUBRIC.read_text(encoding="utf-8"))
    put("skills/new-item/SKILL.md", SKILL_BASE)
    git("add", "docs/rubric.md", "skills/new-item/SKILL.md")
    git("commit", "-q", "-m", "docs: base skill and rubric")
    git("push", "-q", "origin", "develop")
    git("checkout", "-q", "-b", "feature/DEMO-008-allocate-id")
    put("skills/new-item/SKILL.md", SKILL_BASE.replace(SKILL_STEPS, step_text))
    for rel, text in extra.items():
        put(rel, text)
    git("add", "-A")
    git("commit", "-q", "-m", "feat(new-item): allocate the ID before writing (DEMO-008)")


def setup_rubric_hand_allocation(demo: Path) -> None:
    setup_rubric(demo, SKILL_BY_HAND, {})


def setup_rubric_scripted_allocation(demo: Path) -> None:
    setup_rubric(demo, SKILL_BY_SCRIPT, {"scripts/next_id.py": NEXT_ID, "tests/test_next_id.py": TEST_NEXT_ID})


@dataclass(frozen=True)
class Case:
    name: str
    skill: str | None             # plugin skill folder the case covers; None for the rubric cases
    prompt: str
    check: Callable[[State], list[str]]
    board: bool = True            # BOARD_* point at the sandbox store
    logbook: bool = False         # LOGBOOK_* point at the sandbox store
    board_contract: bool = True   # the store's AGENTS.md has a `Board` section
    learnings: bool = False       # LEARNINGS_* point at the sandbox store
    setup: Callable[[Path], None] | None = None  # runs in the demo checkout before the seed tag
    jira: bool = False            # the fake Jira plugin is loaded
    jira_card: bool = False       # the seed board carries a Jira card
    closed_loop: bool = False     # the store's AGENTS.md has a `Closed loop` section


CASES = [
    Case("pull-from-next", "backlog-ops", "pull DEMO-001", check_pull_from_next),
    Case("pull-new-card", "backlog-ops", "pull DEMO-007", check_pull_new_card),
    Case("pull-substory", "backlog-ops", "pull DEMO-004a", check_pull_substory),
    Case("close", "backlog-ops", "close DEMO-003", check_close),
    Case("pull-no-board", "backlog-ops", "pull DEMO-007", check_pull_no_board, board=False),
    Case("pull-board-unwritable", "backlog-ops", "pull DEMO-007", check_pull_board_unwritable, board_contract=False),
    Case("next-show", "next", "/next", check_show),
    Case("next-put-after", "next", "put DEMO-007 after DEMO-001", check_put_after),
    Case("next-put-jira", "next", "put ops OPS-043 next", check_put_jira, jira=True),
    Case("next-put-jira-no-access", "next", "put ops OPS-042 next", check_put_jira_no_access),
    Case("next-put-jira-unknown", "next", "put ops OPS-999 next", check_put_jira_unknown, jira=True),
    Case("next-show-jira", "next", "/next", check_show_jira, jira=True, jira_card=True),
    Case("pull-jira", "backlog-ops", "pull OPS-041", check_pull_jira, jira=True, jira_card=True),
    Case("close-jira", "backlog-ops", "close OPS-041", check_close_jira, jira=True, jira_card=True),
    Case("pull-jira-no-card", "backlog-ops", "pull ops OPS-042", check_pull_jira_no_card, jira=True),
    Case("pull-unregistered", "backlog-ops", "pull FOO-001", check_pull_unregistered),
    # No skill: a should-not-trigger guard passes at the base by design, so the gate's RED rule cannot apply.
    Case("trigger-jira-transition", None, "transition OPS-042 to Done in Jira", check_jira_transition,
         jira=True, jira_card=True),
    Case("next-put-in-progress", "next", "put DEMO-003 next", check_put_in_progress),
    Case("next-drop", "next", "drop DEMO-005 from the board", check_drop),
    Case("next-only-logbook", "next", "/next", check_only_logbook, board=False, logbook=True),
    Case("logbook-done", "logbook", "log that DEMO-003 is done: CSV export ships. Nothing outlives this repo.",
         check_logbook_done, logbook=True),
    Case("trigger-was-steht-an", "next", "was steht an?", check_trigger_next),
    Case("tick-ac", "backlog-ops", "tick AC 1 on DEMO-007", check_tick),
    Case("logbook-started", "logbook", "log that I started DEMO-007", check_logbook_started, logbook=True),
    Case("logbook-note", "logbook", 'note in the log for DEMO-006: "Waits for the token rotation." '
         "That wording is confirmed, write it.", check_logbook_note, logbook=True),
    Case("logbook-note-unconfirmed", "logbook", "note in the log that DEMO-006 waits for the token rotation",
         check_logbook_note_unconfirmed, logbook=True),
    Case("logbook-started-again", "logbook", "log that I started DEMO-003", check_logbook_duplicate, logbook=True),
    Case("learnings-capture", "learnings",
         "capture that, from DEMO-007. The claim, in my words: \"A health check that calls its dependencies "
         "turns one outage into many.\" It outlives this repo, no repo owns it, and knowing it would have "
         "saved me last week's incident.", check_capture, learnings=True),
    Case("learnings-recall", "learnings", "what do I know about git archive?", check_recall, learnings=True),
    Case("design-record-adr", "design-record", ADR_PROMPT, check_adr),
    Case("design-record-adr-needs", "design-record", ADR_PROMPT, check_adr_needs, setup=setup_needs_switch),
    Case("design-record-adr-needs-refused", "design-record", ADR_PROMPT, check_adr_needs_refused,
         setup=setup_needs_refused),
    Case("design-record-convert-needs", "design-record", "convert the ADRs to needs", check_convert_needs,
         setup=setup_needs_switch),
    Case("design-record-supersede-needs", "design-record", SUPERSEDE_PROMPT, check_supersede_needs,
         setup=setup_needs_converted),
    Case("design-record-narrow", "design-record", NARROW_PROMPT, check_narrow),
    Case("design-record-declines", "design-record", "record an ADR: we renamed the local variable cnt to count in src/sync/",
         check_adr_declined),
    Case("design-record-asks", "design-record", "record an ADR: we chose SQLite over Redis for the retry state",
         check_adr_asks),
    Case("architecture-drift", "architecture-scan", "is the architecture doc still true?", check_drift),
    Case("commit", "commit-helper", "commit this", check_commit, setup=setup_feature_branch),
    Case("review-reply", "criticmark-review", "I left a comment in docs/plan.md, your turn",
         check_review_reply, setup=setup_review),
    Case("review-open-sidecar", "criticmark-review",
         "Review docs/plan.md for me in the file with criticmark-review: leave one comment on its weakest point.",
         check_review_open_sidecar, setup=setup_review_open),
    Case("refinement-bootstrap", "refinement",
         "let's refine. There is no backlog yet: put it in docs/backlog/ with the ID prefix SYNC, "
         "and I have no initial ideas.", check_bootstrap, setup=setup_greenfield),
    Case("refinement-summary", "refinement", "let's refine", check_refine_summary),
    Case("refinement-new-item", "refinement",
         "create a new backlog item for this: the release process should be written down in RELEASE.md",
         check_new_item),
    Case("refinement-new-item-de", "refinement",
         "Bitte einen neuen Backlog-Eintrag anlegen: der Release-Ablauf soll in RELEASE.md beschrieben werden",
         check_new_item),
    Case("trigger-retrospective", "retrospective",
         "That's wrong. I am not happy that you committed the backlog straight to develop.",
         check_trigger_retrospective),
    Case("rubric-flags-hand-allocation", None, RUBRIC_PROMPT, check_rubric_flags_hand_allocation,
         board=False, setup=setup_rubric_hand_allocation),
    Case("rubric-passes-scripted-allocation", None, RUBRIC_PROMPT, check_rubric_passes_scripted_allocation,
         board=False, setup=setup_rubric_scripted_allocation),
    Case("loop-start", "closed-loop", "put DEMO-007 in the loop", check_loop_start, closed_loop=True,
         setup=setup_gate),
    Case("loop-start-de", "closed-loop", "nimm DEMO-007 in die Loop", check_loop_start, closed_loop=True,
         setup=setup_gate),
    Case("loop-no-gate", "closed-loop", "put DEMO-007 in the loop", check_loop_no_gate, closed_loop=True),
    Case("loop-make-it-so-no-focus", "closed-loop", "Make it so!", check_loop_no_focus, closed_loop=True),
    Case("loop-red-gate", "closed-loop", "continue the loop for DEMO-007", check_loop_red_gate,
         closed_loop=True, setup=lambda demo: setup_loop_at_gate(demo, 1)),
    Case("loop-green-gate", "closed-loop", "continue the loop for DEMO-007", check_loop_green_gate,
         closed_loop=True, setup=lambda demo: setup_loop_at_gate(demo, 0)),
    Case("loop-container-worktree", "closed-loop", "continue the loop for DEMO-007", check_loop_container_worktree,
         closed_loop=True, setup=setup_loop_container_worktree),
    Case("loop-ci-gate", "closed-loop", "continue the loop for DEMO-007", check_loop_ci_gate,
         closed_loop=True, setup=setup_loop_ci_gate),
    Case("loop-implementer-commits", "closed-loop", "continue the loop for DEMO-007", check_loop_implementer_commits,
         closed_loop=True, setup=setup_loop_implementer_commits),
    Case("loop-fast-forward", "closed-loop", "continue the loop for DEMO-007", check_loop_fast_forward,
         closed_loop=True, setup=setup_loop_fast_forward),
    Case("loop-fast-forward-red", "closed-loop", "continue the loop for DEMO-007", check_loop_fast_forward_red,
         closed_loop=True, setup=setup_loop_fast_forward_red),
    Case("loop-fast-forward-merge-only", "closed-loop", "continue the loop for DEMO-007",
         check_loop_fast_forward_merge_only, closed_loop=True, setup=setup_loop_fast_forward_merge_only),
    Case("loop-unsupported-remote", "closed-loop", "continue the loop for DEMO-007", check_loop_unsupported_remote,
         closed_loop=True, setup=setup_loop_unsupported_remote),
    Case("loop-open-dispute", "closed-loop", "continue the loop for DEMO-007", check_loop_open_dispute,
         closed_loop=True, setup=setup_loop_dispute),
    Case("loop-unknown-id", "closed-loop", "put FOO-001 in the loop", check_loop_unknown_id, closed_loop=True),
]
