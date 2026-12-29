from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from odoo_rich_cli.cli import entrypoint
from odoo_rich_cli.core.project import ProjectError, load_settings
from odoo_rich_cli.core.project_commands import expand, split_command
from odoo_rich_cli.core.runner import ShellResult

COMMANDS = {"uc": "module upgrade catering", "st": "-d staging module list"}


@dataclass
class Result:
    exit_code: int
    stdout: str
    stderr: str

    @property
    def output(self) -> str:
        return self.stdout + self.stderr


Orc = Callable[..., Result]


@pytest.fixture
def orc(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Orc:
    """Runs the installed command's entry point, as the shell does."""

    def run(*args: str) -> Result:
        monkeypatch.setattr("sys.argv", ["orc", *args])
        with pytest.raises(SystemExit) as info:
            entrypoint()
        captured = capsys.readouterr()
        return Result(int(info.value.code or 0), captured.out, captured.err)

    return run


def commands(project: Path, body: str) -> None:
    (project / ".orc.toml").write_text(f"[commands]\n{body}\n", encoding="utf-8")


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ("-C uc", "module upgrade catering"),
        ("--command uc", "module upgrade catering"),
        ("--command=uc", "module upgrade catering"),
        ("-Cuc", "module upgrade catering"),
        ("-C uc sale -d x", "module upgrade catering sale -d x"),
        ("-d x -C uc", "-d x module upgrade catering"),
        ("-C st", "-d staging module list"),
        # Not project commands: an option value, and an argument of the subcommand.
        ("-d -C module list", "-d -C module list"),
        ("run -C uc", "run -C uc"),
        ("-C", "-C"),
    ],
)
def test_expand(args: str, expected: str) -> None:
    assert expand(args.split(), COMMANDS) == expected.split()


def test_split_keeps_windows_paths_and_quotes() -> None:
    line = r'orc exec scripts\fix.py --param "name=Blue Sky" --param tag=#1'
    assert split_command("x", line) == [
        "exec", r"scripts\fix.py", "--param", "name=Blue Sky", "--param", "tag=#1",
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("line", "error"),
    [('exec "a.py', "No closing quotation"), ("orc", "is empty"), ("-C uc", "cannot use -C")],
)
def test_bad_command_lines(line: str, error: str) -> None:
    with pytest.raises(ProjectError, match=error):
        split_command("x", line)


@pytest.mark.parametrize(
    ("content", "error"),
    [
        ('commands = "uc"\n', "must be a table"),
        ("[commands]\nuc = 5\n", "commands.uc: must be text in quotes"),
        ('[commands]\n"-x" = "db list"\n', "may only use"),
        ('[commands]\n"a b" = "db list"\n', "may only use"),
    ],
)
def test_invalid_settings(tmp_path: Path, content: str, error: str) -> None:
    path = tmp_path / ".orc.toml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ProjectError, match=error):
        load_settings(path)


def test_runs_end_to_end(
    orc: Orc, project: Path, fake_db: Callable[..., None], odoo_log: Callable[[], dict[str, Any]]
) -> None:
    commands(project, 'uc = "orc module upgrade catering"')
    fake_db({"catering": "installed"})
    result = orc("-C", "uc", "-d", "staging")
    assert result.exit_code == 0, result.output
    assert result.stdout.strip() == "catering upgraded."
    assert result.stderr.strip() == "orc module upgrade catering -d staging"
    args = odoo_log()["args"]
    assert args[args.index("-u") + 1] == "catering"
    assert args[args.index("-d") + 1] == "staging"


def test_works_from_a_subfolder(orc: Orc, project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    commands(project, 'dbs = "db list --json"')
    (project / "custom").mkdir()
    monkeypatch.chdir(project / "custom")
    with patch("odoo_rich_cli.cli.db.ops.db_list", return_value=ShellResult(True, "", ["a"])):
        result = orc("-C", "dbs")
    assert result.exit_code == 0, result.output
    assert '"a"' in result.stdout
    assert "orc db list" not in result.stdout


def test_unknown_names_say_what_to_do(orc: Orc, project: Path) -> None:
    result = orc("-C", "uc")
    assert result.exit_code == 1
    assert "[commands]" in result.stderr
    commands(project, 'uc = "db list"\nab = "db list"')
    assert "Available: ab, uc" in orc("-C", "nope").stderr


def test_missing_name_is_a_usage_error(orc: Orc, project: Path) -> None:
    assert orc("-C").exit_code == 2


@pytest.mark.parametrize("args", [["-c", "uc"], ["-c", "uc", "db", "list"], ["--config=uc"]])
def test_lowercase_c_suggests_the_project_command(orc: Orc, project: Path, args: list[str]) -> None:
    commands(project, 'uc = "db list"')
    result = orc(*args)
    assert result.exit_code == 1
    assert "Did you mean: orc -C uc" in result.stderr


def test_no_suggestion_for_real_or_unknown_config_files(orc: Orc, project: Path) -> None:
    commands(project, 'uc = "db list"')
    assert "Did you mean" not in orc("-c", "other", "db", "list").output
    (project / "uc").write_text("[options]\ndb_name = x\n", encoding="utf-8")
    with patch("odoo_rich_cli.cli.db.ops.db_list", return_value=ShellResult(True, "", ["a"])):
        result = orc("-c", "uc", "db", "list")
    assert result.exit_code == 0, result.output
