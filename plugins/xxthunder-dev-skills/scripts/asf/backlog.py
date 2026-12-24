"""Mechanical backlog operations: the item files are the truth (ADR-0009).

The README's table of contents is derived from the items and rewritten by
this script; the skills call it instead of editing the TOC by hand.
"""
from __future__ import annotations

import argparse
import io
import re
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

ITEM_FILE_RE = re.compile(r"^([a-z]+)-(\d{3})([a-z]?)\.md$")
HEADING_RE = re.compile(r"^#\s+\[([A-Z]+-\d{3}[a-z]?)\]\s*(.*)$", re.M)
STATUS_RE = re.compile(r"^\*\*Status\*\*:[ \t]*(.+?)[ \t]*$", re.M)
PRIORITY_RE = re.compile(r"^\*\*Priority\*\*:[ \t]*(.+?)[ \t]*$", re.M)
HEADER_RE = re.compile(r"\A---\n(.*?\n)?---\n", re.S)
HEADER_STATUS_RE = re.compile(r"^status:[ \t]*(.+?)[ \t]*$", re.M)
HEADER_PRIORITY_RE = re.compile(r"^priority:[ \t]*(.+?)[ \t]*$", re.M)
TOC_LINE_RE = re.compile(r"^\s*- \[.*?\]\(([a-z]+-\d{3}[a-z]?\.md)\)")
PREFIX_NOTE_RE = re.compile(r"\*\*ID prefix\*\*:\s*`([A-Z]+)`")
DATE_RE = re.compile(r"\((.+)\)$")
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
CODE_RE = re.compile(r"^```.*?^```|`[^`\n]+`", re.M | re.S)
SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
DONE_MARK = "✅ DONE - "
OTHER_DONE_MARK_RE = re.compile(r"^(?:✅\s*)?(?:DONE|COMPLETED)\s*[-—–:]\s*")

SECTIONS = ("Open", "In Progress", "Done", "Superseded")
ALWAYS_SHOWN = ("Open", "In Progress", "Done")
CLOSED = ("Done", "Superseded")
TOC_HEADING = "## Table of Contents"
BACKLOG_IN_REPO = "docs/backlog"
REMOTE = "origin"
REFINEMENT_TITLE = "Backlog refinement"
PRIORITIES = ("High", "Medium", "Low", "—")
SKELETON = """\
---
status: Open
priority: {priority}
component: <path/to/affected/file>
---

# [{id}] {title}

## Summary

As a <user role>, I want <feature> so that <benefit>.

## Description

<Problem statement. Current behavior. Why this matters.>

## Acceptance criteria

- [ ] <First verifiable criterion>
"""


class BacklogError(Exception):
    """A backlog the script cannot work on safely; the message says why."""


@dataclass(frozen=True)
class Item:
    path: Path
    id: str
    title: str
    status: str
    marked: bool
    priority: str | None = None
    header: bool = False
    text: str = field(default="", repr=False)  # the whole file, with LF line endings

    @property
    def sort_key(self) -> tuple[str, int, str]:
        prefix, number, letter = ITEM_FILE_RE.match(self.path.name).groups()
        return prefix, int(number), letter

    @property
    def section(self) -> str:
        for name in SECTIONS:
            if self.status == name or self.status.startswith(f"{name} ("):
                return name
        raise BacklogError(f"{self.path.name}: unknown status {self.status!r}")


def read_text(path: Path) -> tuple[str, bool]:
    """Return the file's text with LF line endings, and whether it used CRLF."""
    raw = path.read_bytes().decode("utf-8")
    return raw.replace("\r\n", "\n"), "\r\n" in raw


def write_text(path: Path, text: str, crlf: bool) -> None:
    path.write_bytes((text.replace("\n", "\r\n") if crlf else text).encode("utf-8"))


def item_files(backlog: Path) -> list[Path]:
    return sorted(p for p in backlog.iterdir() if ITEM_FILE_RE.match(p.name))


def parse_item(path: Path) -> Item:
    """Read an item with a YAML header, or an older one with bold `**Status**:` lines."""
    text, _ = read_text(path)
    heading = HEADING_RE.search(text)
    header = HEADER_RE.match(text)
    if heading is None:
        raise BacklogError(f"{path.name}: no '# [PREFIX-###] Title' heading")
    if header:
        fields = header.group(1) or ""
        status, priority = HEADER_STATUS_RE.search(fields), HEADER_PRIORITY_RE.search(fields)
        if status is None:
            raise BacklogError(f"{path.name}: no 'status:' in the YAML header")
        status_value = status.group(1).strip("\"'")
        priority_value = priority.group(1).strip("\"'") if priority else None
    else:
        status, priority = STATUS_RE.search(text), PRIORITY_RE.search(text)
        if status is None:
            raise BacklogError(f"{path.name}: no '**Status**:' line")
        status_value = status.group(1)
        priority_value = priority.group(1) if priority else None
    title = heading.group(2).removeprefix(DONE_MARK)
    marked = heading.group(2).startswith(DONE_MARK)
    return Item(path, heading.group(1), title, status_value, marked, priority_value, header is not None, text)


def load_items(backlog: Path) -> list[Item]:
    return [parse_item(p) for p in item_files(backlog)]


def toc_line(item: Item) -> str:
    return f"- [{item.id} — {item.title}]({item.path.name})"


def render_toc(items: list[Item]) -> str:
    """The TOC block body: one section per status, newest ID first."""
    by_section: dict[str, list[Item]] = {name: [] for name in SECTIONS}
    for item in items:
        by_section[item.section].append(item)
    out = []
    for name in SECTIONS:
        members = sorted(by_section[name], key=lambda i: i.sort_key, reverse=True)
        if not members and name not in ALWAYS_SHOWN:
            continue
        out.append(f"### {name}\n")
        out.extend(f"{toc_line(i)}\n" for i in members)
        out.append("\n")
    return "".join(out)


def toc_block(lines: list[str]) -> tuple[int, int]:
    """Line indices (start, end) of the TOC body: after its heading, up to the
    next level-two heading or horizontal rule, or the end of the file."""
    try:
        start = lines.index(TOC_HEADING) + 1
    except ValueError:
        raise BacklogError(f"README.md: no '{TOC_HEADING}' heading") from None
    end = start
    while end < len(lines) and not (lines[end].startswith("## ") or lines[end] == "---"):
        end += 1
    return start, end


def check_block_is_derived(lines: list[str], start: int, end: int, backlog: Path, items: list[Item]) -> None:
    """Refuse any line in the TOC block that no item produces."""
    headings = {f"### {name}" for name in SECTIONS}
    rendered = {toc_line(i) for i in items}
    for n in range(start, end):
        line = lines[n]
        if not line.strip() or line in headings or line.strip() in rendered:
            continue
        link = TOC_LINE_RE.match(line)
        if link and (backlog / link.group(1)).is_file():
            if not line[link.end():].strip():
                continue
            raise BacklogError(
                f"README.md:{n + 1}: {line!r} carries text after its link, which the table of "
                "contents does not keep; move the text into the item or below the table of contents"
            )
        raise BacklogError(
            f"README.md:{n + 1}: {line!r} is not derived from an item; "
            "move it out of the table of contents"
        )


def derived_readme(backlog: Path) -> tuple[str, str, bool]:
    """Return (current, derived) README text and whether it uses CRLF."""
    current, crlf = read_text(backlog / "README.md")
    lines = current.split("\n")
    start, end = toc_block(lines)
    items = load_items(backlog)
    check_block_is_derived(lines, start, end, backlog, items)
    head = "\n".join(lines[:start]) + "\n\n"
    tail = "\n".join(lines[end:])
    return current, head + render_toc(items) + tail, crlf


def write_toc(backlog: Path) -> None:
    current, derived, crlf = derived_readme(backlog)
    if derived != current:
        write_text(backlog / "README.md", derived, crlf)


def id_prefix(backlog: Path) -> str:
    """The prefix a new item takes, as stated in the README's Notes."""
    text, _ = read_text(backlog / "README.md")
    m = PREFIX_NOTE_RE.search(text)
    if m is None:
        raise BacklogError("README.md: no '**ID prefix**: `PREFIX`' line in the Notes")
    return m.group(1)


def next_id(backlog: Path, parent: str | None = None) -> str:
    """The next free top-level ID, or the next substory ID under *parent*."""
    prefix = id_prefix(backlog).lower()
    parts = [ITEM_FILE_RE.match(p.name).groups() for p in item_files(backlog)]
    if parent is None:
        numbers = [int(n) for pre, n, _ in parts if pre == prefix]
        return f"{prefix.upper()}-{max(numbers, default=0) + 1:03d}"
    m = re.fullmatch(r"([A-Za-z]+)-(\d{3})", parent)
    if m is None or not (backlog / f"{parent.lower()}.md").is_file():
        raise BacklogError(f"{parent}: no such top-level item to add a substory to")
    pre, number = m.group(1).lower(), m.group(2)
    letters = [letter for p, n, letter in parts if p == pre and n == number and letter]
    following = chr(ord(max(letters)) + 1) if letters else "a"
    return f"{parent.upper()}{following}"


def new_item(backlog: Path, title: str, parent: str | None = None, priority: str = "Medium") -> Path:
    """Write a new Open item from the skeleton under the next free ID, or the next
    substory ID under *parent*, and rewrite the TOC; return the item's path.

    Everything that can refuse is checked before the first file is written.
    """
    title = title.strip()
    if not title or "\n" in title:
        raise BacklogError(f"title {title!r} is not one line of text")
    if priority not in PRIORITIES:
        raise BacklogError(f"unknown priority {priority!r}; use one of {', '.join(PRIORITIES)}")
    derived_readme(backlog)
    item_id = next_id(backlog, parent)
    path = backlog / f"{item_id.lower()}.md"
    write_text(path, SKELETON.format(id=item_id, title=title, priority=priority), crlf=False)
    write_toc(backlog)
    return path


def item_path(backlog: Path, item_id: str) -> Path:
    path = backlog / f"{item_id.lower()}.md"
    if not ITEM_FILE_RE.match(path.name) or not path.is_file():
        raise BacklogError(f"{item_id}: no such item")
    return path


def find_item(backlog: Path, item_id: str) -> Item:
    return parse_item(item_path(backlog, item_id))


def epics(backlog: Path) -> set[tuple[str, str]]:
    """(prefix, number) of every item that has a substory, read from the file names."""
    return {(prefix, number) for prefix, number, letter in
            (ITEM_FILE_RE.match(p.name).groups() for p in item_files(backlog)) if letter}


def is_epic(item: Item, epics: set[tuple[str, str]]) -> bool:
    """Whether *item* is a top-level item that has a substory; *epics* is what `epics()` returns."""
    prefix, number, letter = item.sort_key
    return not letter and (prefix, f"{number:03d}") in epics


def is_work_in_progress(item: Item, epics: set[tuple[str, str]]) -> bool:
    """In Progress as work someone started: not an epic, which is In Progress
    because a substory is, and not the standing refinement item, which never closes."""
    return item.status == "In Progress" and not is_epic(item, epics) and item.title != REFINEMENT_TITLE


def show(backlog: Path, ids: list[str], in_progress: bool = False) -> tuple[list[str], list[str]]:
    """One `ID<TAB>status<TAB>priority<TAB>title` line per item, and one problem per
    ID that names no item or item that does not parse.

    Without *ids*, every item, oldest first. Read-only; a missing priority prints as `—`.
    With *in_progress*, only the items that are work in progress (`is_work_in_progress`).
    """
    lines, problems = [], []
    paths = []
    with_substories = epics(backlog) if in_progress else set()
    for item_id in ids:
        try:
            paths.append(item_path(backlog, item_id))
        except BacklogError as e:
            problems.append(str(e))
    for path in paths if ids else item_files(backlog):
        try:
            item = parse_item(path)
        except BacklogError as e:
            problems.append(str(e))
            continue
        if in_progress and not is_work_in_progress(item, with_substories):
            continue
        lines.append(f"{item.id}\t{item.status}\t{item.priority or '—'}\t{item.title}")
    return lines, problems


def substories(items: list[Item], epic: Item) -> list[Item]:
    prefix, number, letter = epic.sort_key
    if letter:
        return []
    return [i for i in items if i.sort_key[:2] == (prefix, number) and i.sort_key[2]]


def is_closed(item: Item) -> bool:
    try:
        return item.section in CLOSED
    except BacklogError:
        return False


def open_substories(items: list[Item], epic: Item) -> list[str]:
    return [s.id for s in substories(items, epic) if not is_closed(s)]


def parent_of(backlog: Path, item: Item) -> Item | None:
    prefix, number, letter = item.sort_key
    path = backlog / f"{prefix}-{number:03d}.md"
    return parse_item(path) if letter and path.is_file() else None


def write_status(item: Item, status: str, today: str) -> None:
    """Rewrite the item's status line and heading marker; nothing else.

    An item with a YAML header keeps its status there and has no done marker.
    """
    text, crlf = read_text(item.path)
    value = f"{status} ({today})" if status in CLOSED else status
    header = HEADER_RE.match(text)
    if header:
        fields = HEADER_STATUS_RE.sub(f"status: {value}", header.group(1), count=1)
        text = f"---\n{fields}---\n{text[header.end():]}"
        mark = ""
    else:
        text = STATUS_RE.sub(f"**Status**: {value}", text, count=1)
        mark = DONE_MARK if status == "Done" else ""
    text = HEADING_RE.sub(lambda m: f"# [{m.group(1)}] {mark}{item.title}", text, count=1)
    write_text(item.path, text, crlf)


def set_status(backlog: Path, item_id: str, status: str, today: str) -> list[str]:
    """Set an item's status, cascade to its epic, and rewrite the TOC.

    Everything that can refuse is checked before the first file is written.
    """
    if status not in SECTIONS:
        raise BacklogError(f"unknown status {status!r}; use one of {', '.join(SECTIONS)}")
    item = find_item(backlog, item_id)
    derived_readme(backlog)
    items = load_items(backlog)
    if status == "Done":
        still_open = open_substories(items, item)
        if still_open:
            raise BacklogError(f"{item.id}: cannot close while {', '.join(still_open)} is not closed")

    messages = [f"{item.id}: {item.section} → {status}"]
    write_status(item, status, today)
    parent = parent_of(backlog, item)
    if parent is not None and status != "Open" and parent.section == "Open":
        write_status(parent, "In Progress", today)
        messages.append(f"{parent.id}: Open → In Progress (epic follows {item.id})")
    if parent is not None and status in CLOSED and parent.section not in CLOSED:
        if not open_substories(load_items(backlog), parent):
            messages.append(f"{parent.id}: every substory is closed; the epic can be closed")
    write_toc(backlog)
    return messages


def check_item(item: Item) -> list[str]:
    problems = []
    if item.id.lower() != item.path.stem:
        problems.append(f"{item.path.name}: heading says {item.id}")
    try:
        section = item.section
    except BacklogError as e:
        return problems + [str(e)]
    m = DATE_RE.search(item.status)
    if m:
        try:
            date.fromisoformat(m.group(1))
        except ValueError:
            problems.append(f"{item.path.name}: date {m.group(1)!r} does not parse")
    if item.header and item.marked:
        problems.append(f"{item.path.name}: an item with a YAML header has no done marker in its heading")
    if item.marked and section != "Done":
        problems.append(f"{item.path.name}: heading marked DONE but status is {item.status!r}")
    other_mark = OTHER_DONE_MARK_RE.match(item.title)
    if other_mark:
        problems.append(
            f"{item.path.name}: heading starts with {other_mark.group(0)!r}, not the done marker {DONE_MARK!r}"
        )
    return problems


def check_links(path: Path) -> list[str]:
    problems = []
    text, _ = read_text(path)
    for target in LINK_RE.findall(CODE_RE.sub("", text)):
        target = target.split("#", 1)[0].strip()
        if not target or SCHEME_RE.match(target):
            continue
        if not (path.parent / target).exists():
            problems.append(f"{path.name}: link {target!r} resolves to nothing")
    return problems


def check(backlog: Path) -> list[str]:
    """Every problem in the backlog, as one line each; empty when clean."""
    problems: list[str] = []
    items: list[Item] = []
    for path in item_files(backlog):
        try:
            items.append(parse_item(path))
        except BacklogError as e:
            problems.append(str(e))
    for item in items:
        problems += check_item(item)
    for item in items:
        if item.status.startswith("Done"):
            still_open = open_substories(items, item)
            if still_open:
                problems.append(f"{item.id} is Done while {', '.join(still_open)} is not closed")
    for path in item_files(backlog) + [backlog / "README.md"]:
        problems += check_links(path)
    try:
        current, derived, _ = derived_readme(backlog)
    except BacklogError as e:
        if str(e) not in problems:
            problems.append(str(e))
    else:
        if derived != current:
            problems.append("README.md: the table of contents differs from the items; run `backlog.py toc`")
    return problems


def git(repo: Path, *args: str) -> bytes:
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True)
    if result.returncode != 0:
        said = result.stderr.decode("utf-8", "replace").strip().splitlines()
        raise BacklogError(f"{repo}: git {args[0]}: {said[0] if said else f'exit {result.returncode}'}")
    return result.stdout


@contextmanager
def remote_backlog(repo: Path) -> Iterator[Path]:
    """The backlog of *repo* as its remote's default branch has it now (ADR-0010).

    Fetches, sets `origin/HEAD` from the remote — a fetch does not — and exports
    `docs/backlog/` at that ref into a temporary directory, removed afterwards.
    The working tree, index and `HEAD` of *repo* stay as they were.
    """
    git(repo, "fetch", "-q", REMOTE)
    git(repo, "remote", "set-head", REMOTE, "--auto")
    archive = git(repo, "archive", "--format=tar", f"{REMOTE}/HEAD", BACKLOG_IN_REPO)
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(tmp, filter="data")
        yield Path(tmp) / BACKLOG_IN_REPO


def find_backlog(start: Path) -> Path:
    """The nearest `docs/backlog/` with a README, from *start* upwards."""
    for d in [start, *start.parents]:
        if (d / "docs" / "backlog" / "README.md").is_file():
            return d / "docs" / "backlog"
    raise BacklogError(f"no docs/backlog/README.md above {start}; name the directory with --dir")


def print_show(lines: list[str], problems: list[str]) -> int:
    for line in lines:
        print(line)
    for problem in problems:
        print(f"backlog: {problem}", file=sys.stderr)
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--dir", type=Path, help="backlog directory (default: docs/backlog/ of this repository)")
    where.add_argument("--repo", type=Path, help="read the backlog of the repository at REPO as its remote's default "
                       "branch has it, after a fetch; its working tree stays untouched (show only)")
    sub = parser.add_subparsers(dest="command", required=True)
    p_next = sub.add_parser("next-id", help="print the next free ID, or the next substory ID under PARENT")
    p_next.add_argument("parent", nargs="?")
    p_new = sub.add_parser("new", help="write a new Open item from the skeleton, rewrite the TOC, print its path")
    p_new.add_argument("title")
    p_new.add_argument("--parent", help="make it the next substory of this top-level item")
    p_new.add_argument("--priority", choices=PRIORITIES, default="Medium")
    p_set = sub.add_parser("set-status", help="set an item's status, cascade to its epic, rewrite the TOC")
    p_set.add_argument("id")
    p_set.add_argument("status", choices=SECTIONS)
    p_set.add_argument("--date", default=date.today().isoformat(), help="date for Done or Superseded (default: today)")
    sub.add_parser("toc", help="rewrite the README table of contents from the items")
    sub.add_parser("check", help="list every problem in the backlog; exit 1 if there is one")
    p_show = sub.add_parser("show", help="print ID, status, priority and title of the items, tab-separated; all without IDs")
    p_show.add_argument("ids", nargs="*")
    p_show.add_argument("--in-progress", action="store_true",
                        help="only items In Progress as work: no epic, no standing refinement item")
    args = parser.parse_args(argv)

    try:
        if args.repo:
            if args.command != "show":
                raise BacklogError(f"--repo reads another repository; it serves show only, not {args.command}")
            with remote_backlog(args.repo) as b:
                return print_show(*show(b, args.ids, args.in_progress))
        b = args.dir or find_backlog(Path.cwd())
        if args.command == "next-id":
            print(next_id(b, args.parent))
        elif args.command == "new":
            print(new_item(b, args.title, args.parent, args.priority))
        elif args.command == "set-status":
            for message in set_status(b, args.id, args.status, args.date):
                print(message)
        elif args.command == "toc":
            write_toc(b)
        elif args.command == "show":
            return print_show(*show(b, args.ids, args.in_progress))
        else:
            problems = check(b)
            for problem in problems:
                print(problem)
            return 1 if problems else 0
    except BacklogError as e:
        print(f"backlog: {e}", file=sys.stderr)
        return 1
    return 0
