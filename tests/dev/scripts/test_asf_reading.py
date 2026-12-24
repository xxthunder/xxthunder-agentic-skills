"""What a web board reads through the public interface of the package `asf` (XAS-114).

Everything here goes through `from asf import ...`, never through a module of the
package. Expectations are literal text written by hand, never computed by the code
under test.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from asf import (BacklogError, Card, epics, is_epic, parent_of, parse_item, read_order,
                 read_registry, remote_backlog)

WEB = "https://example.com/team/demo"
DOCS = f"{WEB}/src/branch/develop/docs/backlog"
JIRA = "https://jira.example.com"

REGISTRY = (
    "# Repositories\n\n"
    "| Repo | Remote | IDs | What it is |\n|---|---|---|---|\n"
    f"| [demo]({WEB}) | `git@example.com:team/demo.git` | DEMO | Demo service |\n\n"
    "| Jira project | Site | Key | What it is |\n|---|---|---|---|\n"
    f"| [ops]({JIRA}/projects/OPS) | {JIRA} | OPS | Ops team |\n"
)

HEAD = "| Next | In Progress |\n|---|---|\n"
INTRO = "# Board\n\nWhat comes next.\n\n"

REASONED = f"[DEMO-001]({DOCS}/demo-001.md) · [demo]({WEB}) — Alpha · before the export"
PLAIN = f"[DEMO-002]({DOCS}/demo-002.md) · [demo]({WEB}) — Beta"
JIRA_CARD = f"[OPS-043]({JIRA}/browse/OPS-043) · [ops]({JIRA}/projects/OPS) — Renew the certificate"
ISSUE_CARD = f"[#12]({WEB}/issues/12) · [demo]({WEB}) · after the release"
RUNNING = f"[DEMO-009]({DOCS}/demo-009.md) · [demo]({WEB}) — Running"


def git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com",
         "-c", "commit.gpgsign=false", *args],
        cwd=cwd, capture_output=True, check=True)


def write(path: Path, text: str, eol: str = "\n") -> Path:
    path.write_bytes(text.replace("\n", eol).encode("utf-8"))
    return path


def make_backlog(tmp_path: Path, names: list[str]) -> Path:
    """A backlog directory holding one older-form item file per name, such as `demo-004a.md`."""
    b = tmp_path / "backlog"
    b.mkdir()
    for name in names:
        iid = name[:8].upper() + name[8:-3]  # DEMO-004 and DEMO-004a
        write(b / name, f"# [{iid}] Title {iid}\n\n**Status**: Open\n**Priority**: Medium\n\nBody.\n")
    return b


def board_of(rows: list[str]) -> str:
    return INTRO + HEAD + "".join(rows)


# ---------- Item.text ----------

def test_item_text_is_the_whole_file_of_an_item_with_a_yaml_header(tmp_path):
    # Arrange
    text = "---\nstatus: Open\npriority: High\n---\n\n# [DEMO-001] Alpha\n\n## Summary\n\nBody.\n"
    path = write(tmp_path / "demo-001.md", text)

    # Act
    item = parse_item(path)

    # Assert
    assert item.text == (
        "---\nstatus: Open\npriority: High\n---\n\n# [DEMO-001] Alpha\n\n## Summary\n\nBody.\n")


def test_item_text_is_the_whole_file_of_an_item_with_bold_status_lines(tmp_path):
    # Arrange
    text = "# [DEMO-001] Alpha\n\n**Status**: Open\n**Priority**: High\n\nBody.\n"
    path = write(tmp_path / "demo-001.md", text)

    # Act
    item = parse_item(path)

    # Assert
    assert item.text == "# [DEMO-001] Alpha\n\n**Status**: Open\n**Priority**: High\n\nBody.\n"


def test_item_text_of_a_file_with_crlf_has_lf_only(tmp_path):
    # Arrange
    path = write(tmp_path / "demo-001.md",
                 "# [DEMO-001] Alpha\n\n**Status**: Open\n\nBody.\n", eol="\r\n")

    # Act
    item = parse_item(path)

    # Assert
    assert item.text == "# [DEMO-001] Alpha\n\n**Status**: Open\n\nBody.\n"
    assert "\r" not in item.text


def test_item_text_is_not_part_of_the_repr(tmp_path):
    # Arrange
    path = write(tmp_path / "demo-001.md", "# [DEMO-001] Alpha\n\n**Status**: Open\n\nSECRETBODY\n")

    item = parse_item(path)

    # Act
    shown = repr(item)

    # Assert
    assert "SECRETBODY" in item.text
    assert "SECRETBODY" not in shown


def test_item_text_survives_the_remote_backlog_block_and_is_the_remotes_text(tmp_path):
    # Arrange
    bare = tmp_path / "remote.git"
    bare.mkdir()
    git(bare, "init", "-q", "--bare", "-b", "trunk")
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    git(upstream, "init", "-q", "-b", "trunk")
    git(upstream, "remote", "add", "origin", str(bare))
    docs = upstream / "docs" / "backlog"
    docs.mkdir(parents=True)
    write(docs / "demo-001.md", "# [DEMO-001] Alpha\n\n**Status**: Open\n\nAs published.\n")
    write(docs / "README.md", "# Backlog\n")
    git(upstream, "add", "-A")
    git(upstream, "commit", "-q", "-m", "items")
    git(upstream, "push", "-q", "origin", "HEAD")
    git(tmp_path, "clone", "-q", str(bare), "checkout")
    checkout = tmp_path / "checkout"
    write(checkout / "docs" / "backlog" / "demo-001.md",
          "# [DEMO-001] Alpha\n\n**Status**: Open\n\nChanged in the working tree.\n")

    # Act
    with remote_backlog(checkout) as b:
        item = parse_item(b / "demo-001.md")

    # Assert
    assert not b.exists()
    assert item.text == "# [DEMO-001] Alpha\n\n**Status**: Open\n\nAs published.\n"


# ---------- is_epic and parent_of ----------

def test_is_epic_is_true_for_an_item_that_has_a_substory(tmp_path):
    # Arrange
    b = make_backlog(tmp_path, ["demo-001.md", "demo-004.md", "demo-004a.md"])
    item = parse_item(b / "demo-004.md")

    # Act
    result = is_epic(item, epics(b))

    # Assert
    assert result is True


def test_is_epic_is_false_for_a_substory(tmp_path):
    # Arrange
    b = make_backlog(tmp_path, ["demo-004.md", "demo-004a.md"])
    item = parse_item(b / "demo-004a.md")

    # Act
    result = is_epic(item, epics(b))

    # Assert
    assert result is False


def test_is_epic_is_false_for_an_item_without_substories(tmp_path):
    # Arrange
    b = make_backlog(tmp_path, ["demo-001.md", "demo-004.md", "demo-004a.md"])
    item = parse_item(b / "demo-001.md")

    # Act
    result = is_epic(item, epics(b))

    # Assert
    assert result is False


def test_parent_of_a_substory_is_its_epic(tmp_path):
    # Arrange
    b = make_backlog(tmp_path, ["demo-004.md", "demo-004a.md"])
    sub = parse_item(b / "demo-004a.md")

    # Act
    parent = parent_of(b, sub)

    # Assert
    assert parent is not None
    assert parent.id == "DEMO-004"


def test_parent_of_a_top_level_item_is_none(tmp_path):
    # Arrange
    b = make_backlog(tmp_path, ["demo-004.md", "demo-004a.md"])
    top = parse_item(b / "demo-004.md")

    # Act
    parent = parent_of(b, top)

    # Assert
    assert parent is None


def test_parent_of_a_substory_whose_epic_has_no_file_is_none(tmp_path):
    # Arrange
    b = make_backlog(tmp_path, ["demo-005a.md"])
    sub = parse_item(b / "demo-005a.md")

    # Act
    parent = parent_of(b, sub)

    # Assert
    assert parent is None


# ---------- read_registry: the remote ----------

def test_registry_gives_the_remote_of_a_repo_without_backticks(tmp_path):
    # Arrange
    registry = write(tmp_path / "repos.md", REGISTRY)

    # Act
    entries = read_registry(registry)

    # Assert
    assert entries["demo"].remote == "git@example.com:team/demo.git"


def test_registry_gives_a_jira_project_an_empty_remote_and_its_site(tmp_path):
    # Arrange
    registry = write(tmp_path / "repos.md", REGISTRY)

    # Act
    entries = read_registry(registry)

    # Assert
    assert entries["ops"].remote == ""
    assert entries["ops"].site == "https://jira.example.com"


def test_registry_with_crlf_gives_the_same_values_as_with_lf(tmp_path):
    # Arrange
    registry = write(tmp_path / "repos.md", REGISTRY, eol="\r\n")

    # Act
    entries = read_registry(registry)

    # Assert
    assert entries["demo"].remote == "git@example.com:team/demo.git"
    assert entries["demo"].web == WEB
    assert entries["ops"].site == "https://jira.example.com"
    assert entries["ops"].key == "OPS"


# ---------- read_order ----------

def test_read_order_gives_a_card_with_a_reason(tmp_path):
    # Arrange
    board = write(tmp_path / "board.md", board_of([f"| {REASONED} | |\n"]))

    # Act
    cards = read_order(board)

    # Assert
    assert cards == [Card("demo", "DEMO-001", "before the export")]


def test_read_order_gives_a_card_without_a_reason_an_empty_reason(tmp_path):
    # Arrange
    board = write(tmp_path / "board.md", board_of([f"| {PLAIN} | |\n"]))

    # Act
    cards = read_order(board)

    # Assert
    assert cards == [Card("demo", "DEMO-002", "")]


def test_read_order_gives_a_jira_card_by_its_project_name_and_key(tmp_path):
    # Arrange
    board = write(tmp_path / "board.md", board_of([f"| {JIRA_CARD} | |\n"]))

    # Act
    cards = read_order(board)

    # Assert
    assert cards == [Card("ops", "OPS-043", "")]


def test_read_order_gives_an_issue_card_its_reason_and_no_title(tmp_path):
    # Arrange
    board = write(tmp_path / "board.md", board_of([f"| {ISSUE_CARD} | |\n"]))

    # Act
    cards = read_order(board)

    # Assert
    assert cards == [Card("demo", "#12", "after the release")]


def test_read_order_keeps_the_order_of_the_file_and_skips_in_progress(tmp_path):
    # Arrange
    board = write(tmp_path / "board.md", board_of([
        f"| {REASONED} | {RUNNING} |\n",
        f"| {PLAIN} | |\n",
        f"| {JIRA_CARD} | |\n",
        f"| {ISSUE_CARD} | |\n",
    ]))

    # Act
    cards = read_order(board)

    # Assert
    assert cards == [
        Card("demo", "DEMO-001", "before the export"),
        Card("demo", "DEMO-002", ""),
        Card("ops", "OPS-043", ""),
        Card("demo", "#12", "after the release"),
    ]


def test_read_order_of_an_empty_board_is_an_empty_list(tmp_path):
    # Arrange
    board = write(tmp_path / "board.md", board_of([]))

    # Act
    cards = read_order(board)

    # Assert
    assert cards == []


def test_read_order_unescapes_a_pipe_in_a_reason(tmp_path):
    # Arrange
    row = f"[DEMO-001]({DOCS}/demo-001.md) · [demo]({WEB}) — Alpha · a \\| b"
    board = write(tmp_path / "board.md", board_of([f"| {row} | |\n"]))

    # Act
    cards = read_order(board)

    # Assert
    assert cards == [Card("demo", "DEMO-001", "a | b")]


def test_read_order_of_a_board_with_crlf_gives_the_same_cards_as_with_lf(tmp_path):
    # Arrange
    text = board_of([f"| {REASONED} | {RUNNING} |\n", f"| {ISSUE_CARD} | |\n"])
    lf = write(tmp_path / "lf.md", text)
    crlf = write(tmp_path / "crlf.md", text, eol="\r\n")

    # Act
    cards = read_order(crlf)

    # Assert
    assert cards == read_order(lf)
    assert cards == [Card("demo", "DEMO-001", "before the export"),
                     Card("demo", "#12", "after the release")]


def test_read_order_refuses_a_cell_that_is_no_card_and_names_it(tmp_path):
    # Arrange
    board = write(tmp_path / "board.md", board_of([f"| {PLAIN} | |\n", "| just some words | |\n"]))

    # Act
    with pytest.raises(BacklogError) as raised:
        read_order(board)

    # Assert
    assert "just some words" in str(raised.value)


def test_read_order_refuses_a_file_without_the_table(tmp_path):
    # Arrange
    board = write(tmp_path / "board.md", "# Board\n\nNo table here.\n")

    # Act
    with pytest.raises(BacklogError) as raised:
        read_order(board)

    # Assert
    assert "Next" in str(raised.value)
