"""The scripts folder of the plugin is the package `asf` (XAS-114).

The package is installed into an empty environment, as another tool would take it
from git, and the two launchers `backlog.py` and `board.py` keep the way the skills
call the scripts. Nothing here imports the package from the source tree.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = REPO_ROOT / "plugins" / "xxthunder-dev-skills" / "scripts"

PUBLIC_NAMES = [
    "BacklogError",
    "Card",
    "Item",
    "RegistryEntry",
    "epics",
    "is_epic",
    "item_files",
    "parent_of",
    "parse_item",
    "read_order",
    "read_registry",
    "remote_backlog",
]

WEB = "https://example.com/team/demo"
REGISTRY = (
    "# Repositories\n\n| Repo | Remote | IDs | What it is |\n|---|---|---|---|\n"
    f"| [demo]({WEB}) | `git@example.com:team/demo.git` | DEMO | Demo service |\n"
)
BOARD = "# Board\n\nWhat comes next.\n\n| Next | In Progress |\n|---|---|\n"


def run(cmd: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    """Run *cmd* and fail with its stderr when it exits non-zero."""
    result = subprocess.run(cmd, cwd=cwd, capture_output=True)
    assert result.returncode == 0, (
        f"{cmd} exited {result.returncode}\n{result.stderr.decode('utf-8', 'replace')}"
    )
    return result


def git(cwd: Path, *args: str) -> None:
    run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.com",
         "-c", "commit.gpgsign=false", *args], cwd=cwd)


def make_backlog(tmp_path: Path) -> Path:
    """A backlog with DEMO-001 (Open, High, Alpha) in a git repo on branch `develop`."""
    repo = tmp_path / "demo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "develop")
    b = repo / "docs" / "backlog"
    b.mkdir(parents=True)
    (b / "demo-001.md").write_text(
        "# [DEMO-001] Alpha\n\n**Status**: Open\n**Priority**: High\n\nBody.\n",
        encoding="utf-8", newline="\n")
    (b / "README.md").write_text(
        "# Backlog\n\nIntro.\n\n## Table of Contents\n\n### Open\n\n---\n\n## Notes\n\n"
        "- **ID prefix**: `DEMO` (demo)\n", encoding="utf-8", newline="\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "items")
    return b


@pytest.fixture(scope="module")
def installed(tmp_path_factory) -> Path:
    """The python of an empty environment with the package installed from the scripts folder."""
    env = tmp_path_factory.mktemp("env") / "venv"
    run(["uv", "venv", str(env)])
    python = env / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    run(["uv", "pip", "install", "--python", str(python), str(SCRIPTS)])
    return python


def test_the_installed_package_exports_the_public_functions(installed, tmp_path_factory):
    # Arrange
    outside = tmp_path_factory.mktemp("outside")
    code = ("import asf\n"
            "print(\"\\n\".join(sorted(asf.__all__)))\n"
            "for name in asf.__all__:\n"
            "    getattr(asf, name)\n")

    # Act
    result = run([str(installed), "-I", "-c", code], cwd=outside)

    # Assert
    assert result.stdout.decode("utf-8").splitlines() == PUBLIC_NAMES


def test_the_package_holds_only_the_backlog_and_board_modules(installed, tmp_path_factory):
    # Arrange
    outside = tmp_path_factory.mktemp("outside")
    code = ("from importlib.metadata import files\n"
            "for f in files('asf-backlog'):\n"
            "    print(f.as_posix())\n")

    # Act
    result = run([str(installed), "-I", "-c", code], cwd=outside)

    # Assert
    listed = result.stdout.decode("utf-8").splitlines()
    shipped = sorted(p for p in listed if ".dist-info/" not in p and "__pycache__" not in p)
    assert shipped == ["asf/__init__.py", "asf/backlog.py", "asf/board.py"]


def test_the_backlog_launcher_prints_an_item_from_any_directory(tmp_path):
    # Arrange
    b = make_backlog(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()

    # Act
    result = subprocess.run(
        [sys.executable, str(SCRIPTS / "backlog.py"), "--dir", str(b), "show", "DEMO-001"],
        cwd=elsewhere, capture_output=True)

    # Assert
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    assert result.stdout.decode("utf-8").splitlines() == ["DEMO-001\tOpen\tHigh\tAlpha"]


def test_the_board_launcher_puts_a_card(tmp_path):
    # Arrange
    b = make_backlog(tmp_path)
    board = tmp_path / "board.md"
    registry = tmp_path / "repos.md"
    board.write_bytes(BOARD.encode("utf-8"))
    registry.write_bytes(REGISTRY.encode("utf-8"))

    # Act
    result = subprocess.run(
        [sys.executable, str(SCRIPTS / "board.py"), "--board", str(board),
         "--registry", str(registry), "put", "demo", "DEMO-001", "--dir", str(b)],
        capture_output=True)

    # Assert
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    assert "changed: placed DEMO-001 to position 1 in Next" in result.stdout.decode("utf-8").splitlines()


def test_the_launchers_pass_on_a_failure(tmp_path):
    # Arrange
    b = make_backlog(tmp_path)

    # Act
    result = subprocess.run(
        [sys.executable, str(SCRIPTS / "backlog.py"), "--dir", str(b), "show", "DEMO-999"],
        capture_output=True)

    # Assert
    assert result.returncode == 1
    assert "DEMO-999" in result.stderr.decode("utf-8", "replace")
