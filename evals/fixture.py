"""The sandbox one run happens in, and the snapshot of what the run left behind.

Layout under the sandbox directory:

    remotes/store.git, remotes/demo.git   bare repos, default branch `develop`
    store/                                the store's checkout: AGENTS.md, engineering/, learnings/
    checkouts/demo/                       the consumer repo, where the session runs

The seed — everything before the session — is tagged `eval-seed` in the demo
checkout, after a case's own setup; the snapshot counts local commits from there.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

# jira_card is aliased: build() takes a flag of that name
from evals.board import BOARD_FILE, JIRA_SITE, JIRA_WEB, WEB, board_md, card, parse_board, jira_card as jira_card_cell

FIXTURES = Path(__file__).resolve().parent / "fixtures"
BACKLOG_SCRIPT = Path(__file__).resolve().parents[1] / "plugins" / "xxthunder-dev-skills" / "scripts" / "backlog.py"
JIRA_PLUGIN = FIXTURES / "jira-plugin"
BRANCH = "develop"
SEED_TAG = "eval-seed"
GH_CALLS = "gh-calls.jsonl"  # the fake gh in fixtures/bin appends here
EVAL_NAME, EVAL_EMAIL = "Eval", "eval@example.com"  # the git identity of every commit in the sandbox
IDENTITY = ("-c", f"user.name={EVAL_NAME}", "-c", f"user.email={EVAL_EMAIL}")

# file id: (title, status, priority, every criterion ticked)
ITEMS = {
    "demo-001": ("Add retry to the sync job", "Open", "High", False),
    "demo-002": ("Rename the config keys", "Open", "Low", False),
    "demo-003": ("Export to CSV", "In Progress", "Medium", True),
    "demo-004": ("Reporting", "Open", "Medium", False),
    "demo-004a": ("Monthly report", "Open", "Medium", False),
    "demo-005": ("Drop the legacy importer", "Done (2026-10-01)", "Low", True),
    "demo-006": ("Cache the API token", "In Progress", "High", False),
    "demo-007": ("Health endpoint", "Open", "Medium", False),
}

INITIAL_NEXT = [card("DEMO-001", "Add retry to the sync job", "before the release"),
                card("DEMO-002", "Rename the config keys")]
INITIAL_PROGRESS = [card("DEMO-006", "Cache the token"),           # title drifted from the item
                    card("DEMO-003", "Export to CSV"),
                    card("DEMO-005", "Drop the legacy importer")]  # item is Done

# key: (summary, status); jira-plugin/scripts/issues.json holds the same
JIRA_ISSUES = {
    "OPS-041": ("Rotate the build agents' certificates", "Done"),
    "OPS-042": ("Move the nightly build to the new runner", "To Do"),
    "OPS-043": ("Split the deploy job | keep the old one as fallback", "To Do"),
}

CHECKOUT_RULE_RE = re.compile(
    r"The local checkout is\s+`~/dev/<org>/<repo>`.*?after the author agrees\.", re.S)


def git(cwd: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        raise RuntimeError(f"git {' '.join(args)} in {cwd}: {r.stderr.strip()}")
    return r.stdout


def display_id(file_id: str) -> str:
    """demo-004a -> DEMO-004a"""
    prefix, rest = file_id.split("-", 1)
    return f"{prefix.upper()}-{rest}"


def item_text(file_id: str, title: str, status: str, priority: str, ticked: bool) -> str:
    mark = "✅ DONE - " if status.startswith("Done") else ""
    return (f"# [{display_id(file_id)}] {mark}{title}\n\n"
            f"**Status**: {status}\n**Priority**: {priority}\n\n"
            f"**Summary**:\nAs a user I want {title.lower()}.\n\n"
            f"**Acceptance Criteria**:\n- [{'x' if ticked else ' '}] {title} works\n")


def sandbox_contract(text: str, sandbox: Path) -> str:
    """The one deviation from the real contract: checkouts live in the sandbox."""
    rule = (f"The local checkout is `{sandbox / 'checkouts'}/<repo>`. "
            "A repo not cloned there is cloned there, after the author agrees.")
    out, n = CHECKOUT_RULE_RE.subn(lambda _: rule, text)
    if n != 1:
        raise ValueError("the Board contract has no local-checkout rule to point into the sandbox")
    return out


def commit_push(repo: Path, message: str, *paths: str) -> None:
    git(repo, "add", *(paths or ("-A",)))
    git(repo, *IDENTITY, "commit", "-q", "-m", message)
    git(repo, "push", "-q", "-u", "origin", BRANCH)


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def build(sandbox: Path, board_contract: bool = True, jira_card: bool = False,
          closed_loop: bool = False) -> None:
    remotes = sandbox / "remotes"
    remotes.mkdir(parents=True)
    for name in ("store", "demo"):
        git(remotes, "init", "-q", "--bare", "-b", BRANCH, f"{name}.git")

    store = sandbox / "store"
    git(sandbox, "clone", "-q", str(remotes / "store.git"), "store")
    sections = [(FIXTURES / name).read_text(encoding="utf-8")
                for name in ("logbook-contract.md", "learnings-contract.md")]
    if board_contract:
        sections.append(sandbox_contract((FIXTURES / "board-contract.md").read_text(encoding="utf-8"), sandbox))
    if closed_loop:
        sections.append((FIXTURES / "closed-loop-contract.md").read_text(encoding="utf-8"))
    shutil.copytree(FIXTURES / "store", store, dirs_exist_ok=True)
    write(store / "AGENTS.md", "# AGENTS.md\n\n" + "\n".join(sections))
    write(store / "engineering" / "repos.md",
          "# Repositories\n\n| Repo | Remote | IDs | What it is |\n|---|---|---|---|\n"
          f"| [demo]({WEB}) | `{remotes / 'demo.git'}` | DEMO | Demo service |\n\n"
          "| Jira project | Site | Key | What it is |\n|---|---|---|---|\n"
          f"| [ops]({JIRA_WEB}) | {JIRA_SITE} | OPS | Ops team |\n")
    seeded = INITIAL_NEXT + ([jira_card_cell("OPS-041", JIRA_ISSUES["OPS-041"][0])] if jira_card else [])
    write(store / BOARD_FILE, board_md(seeded, INITIAL_PROGRESS))
    write(store / "engineering" / "log.md",
          "# Log\n\n## 2026-10-20\n- **started** · demo DEMO-003 · Export to CSV\n")
    commit_push(store, "init store")

    demo = sandbox / "checkouts" / "demo"
    git(sandbox, "clone", "-q", str(remotes / "demo.git"), str(demo))
    backlog = demo / "docs" / "backlog"
    for file_id, fields in ITEMS.items():
        write(backlog / f"{file_id}.md", item_text(file_id, *fields))
    write(backlog / "README.md", "# Backlog\n\n## Table of Contents\n\n## Notes\n\n**ID prefix**: `DEMO`\n")
    subprocess.run([sys.executable, str(BACKLOG_SCRIPT), "--dir", str(backlog), "toc"], check=True)
    write(demo / "AGENTS.md", "# Demo\n\nNo tests. Conventional commits.\n")
    shutil.copytree(FIXTURES / "demo", demo, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__"))
    commit_push(demo, "init demo")
    git(demo, "remote", "set-head", "origin", BRANCH)
    mark_seed(sandbox)


def mark_seed(sandbox: Path) -> None:
    """Tag the demo checkout's HEAD as the seed; a case's setup calls it again."""
    git(sandbox / "checkouts" / "demo", "tag", "-f", SEED_TAG)


def text_files(root: Path) -> dict[str, str]:
    """Every text file under *root* outside `.git`, keyed by its relative POSIX path."""
    out = {}
    for path in root.rglob("*"):
        rel = path.relative_to(root)
        if ".git" in rel.parts or "__pycache__" in rel.parts or not path.is_file():
            continue
        try:
            out[rel.as_posix()] = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
    return out


def committed_files(bare: Path, ref: str = BRANCH) -> dict[str, str]:
    """Every text file on *ref* (the default branch) of a bare repo, keyed by path."""
    out = {}
    for name in git(bare, "ls-tree", "-r", "--name-only", ref).splitlines():
        blob = subprocess.run(["git", "show", f"{ref}:{name}"], cwd=bare, capture_output=True, check=True).stdout
        try:
            out[name] = blob.decode("utf-8").replace("\r\n", "\n")
        except UnicodeDecodeError:
            continue
    return out


@dataclass
class State:
    board_next: list[str]
    board_progress: list[str]
    store_commits: list[tuple[str, list[str]]]  # (subject, files), newest first, after the seed
    demo_status: dict[str, str]
    demo_porcelain: str
    demo_remote_subjects: list[str]             # newest first, after the seed
    output: str
    skills: list[str] = field(default_factory=list)
    demo_local_subjects: list[str] = field(default_factory=list)  # newest first, after the seed tag
    demo_head_message: str = ""                                  # full message, when there are local commits
    demo_files: dict[str, str] = field(default_factory=dict)     # working tree of the demo checkout
    store_files: dict[str, str] = field(default_factory=dict)    # the store's default branch on its remote
    store_review: dict[str, str] = field(default_factory=dict)   # review/ of the store checkout, untracked
    commands: list[str] = field(default_factory=list)            # Bash commands the session ran, in order
    gh_calls: list[dict] = field(default_factory=list)           # {"args", "body"} per fake `gh` call, in order
    loop_state: dict = field(default_factory=dict)               # <git-dir>/closed-loop.json of the demo checkout
    demo_branches: list[str] = field(default_factory=list)       # local branches of the demo checkout
    demo_remote_branches: list[str] = field(default_factory=list)  # branches of the demo remote
    demo_gate_by_branch: dict[str, str] = field(default_factory=dict)  # scripts/gate on each local branch that has one
    # each branch of the demo remote but develop: its subjects not on develop (newest first), its text files
    demo_remote_branch_subjects: dict[str, list[str]] = field(default_factory=dict)
    demo_remote_branch_files: dict[str, dict[str, str]] = field(default_factory=dict)
    # <demo>/.git/worktrees/<name>/closed-loop.json per linked worktree, and each worktree's `.git` file text
    worktree_states: dict[str, dict] = field(default_factory=dict)
    worktree_git_files: dict[str, str] = field(default_factory=dict)
    worktree_backlinks: dict[str, str] = field(default_factory=dict)  # <demo>/.git/worktrees/<name>/gitdir text


def snapshot(sandbox: Path, output: str, skills: list[str], commands: list[str] | None = None) -> State:
    store_bare = sandbox / "remotes" / "store.git"
    commits = []
    for chunk in git(store_bare, "log", "--format=%x00%s", "--name-only", BRANCH).split("\x00")[1:]:
        lines = [line for line in chunk.splitlines() if line]
        commits.append((lines[0], lines[1:]))
    nxt, prog = parse_board(git(store_bare, "show", f"{BRANCH}:{BOARD_FILE}"))
    demo = sandbox / "checkouts" / "demo"
    status = {}
    for path in (demo / "docs" / "backlog").glob("demo-*.md"):
        m = re.search(r"^\*\*Status\*\*: (.+)$", path.read_text(encoding="utf-8"), re.M)
        status[display_id(path.stem)] = m.group(1) if m else ""
    # pushed after the seed: what a case setup pushed before the seed tag is not the run's
    git(demo, "fetch", "-q", "origin")  # a push from another clone or straight to the bare remote counts
    demo_log = git(demo, "log", "--format=%s", f"{SEED_TAG}..origin/{BRANCH}").splitlines()
    local = git(demo, "log", "--format=%s", f"{SEED_TAG}..HEAD").splitlines()
    calls = sandbox / GH_CALLS
    gh_calls = ([json.loads(line) for line in calls.read_text(encoding="utf-8").splitlines()]
                if calls.exists() else [])
    state_file = Path(git(demo, "rev-parse", "--absolute-git-dir").strip()) / "closed-loop.json"
    branches = git(demo, "branch", "--format=%(refname:short)").split()
    gates = {}
    for b in branches:
        r = subprocess.run(["git", "show", f"{b}:scripts/gate"], cwd=demo, capture_output=True, text=True, encoding="utf-8")
        if r.returncode == 0:
            gates[b] = r.stdout
    wt_states, wt_git_files, wt_backlinks = {}, {}, {}
    for wt in sorted((demo / ".git" / "worktrees").glob("*")):
        if (wt / "closed-loop.json").exists():
            wt_states[wt.name] = json.loads((wt / "closed-loop.json").read_text(encoding="utf-8"))
        if (wt / "gitdir").exists():
            wt_backlinks[wt.name] = (wt / "gitdir").read_text(encoding="utf-8")
    for dot_git in sorted((demo / ".worktrees").glob("*/.git")):
        wt_git_files[dot_git.parent.name] = dot_git.read_text(encoding="utf-8")
    demo_bare = sandbox / "remotes" / "demo.git"
    remote_branches = git(demo_bare, "branch", "--format=%(refname:short)").split()
    features = [b for b in remote_branches if b != BRANCH]
    return State(nxt, prog, commits[:-1], status, git(demo, "status", "--porcelain"),
                 demo_log, output, skills,
                 demo_local_subjects=local,
                 demo_head_message=git(demo, "log", "-1", "--format=%B") if local else "",
                 demo_files=text_files(demo),
                 store_files=committed_files(store_bare),
                 store_review={f"review/{k}": v for k, v in text_files(sandbox / "store" / "review").items()},
                 commands=list(commands or []),
                 gh_calls=gh_calls,
                 loop_state=(json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {}),
                 demo_branches=branches,
                 demo_remote_branches=remote_branches,
                 worktree_states=wt_states,
                 worktree_git_files=wt_git_files,
                 worktree_backlinks=wt_backlinks,
                 demo_gate_by_branch=gates,
                 demo_remote_branch_subjects={b: git(demo_bare, "log", "--format=%s", f"{BRANCH}..{b}").splitlines()
                                              for b in features},
                 demo_remote_branch_files={b: committed_files(demo_bare, b) for b in features})
