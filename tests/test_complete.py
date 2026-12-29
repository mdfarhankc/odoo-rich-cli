from pathlib import Path

import pytest
from typer.testing import CliRunner

from odoo_rich_cli.cli import app
from odoo_rich_cli.cli._complete import complete_module, complete_project_command


def _module(folder: Path) -> None:
    folder.mkdir(parents=True)
    (folder / "__manifest__.py").write_text("{}", encoding="utf-8")


@pytest.fixture
def addons(project: Path) -> Path:
    for name in ("addons/sale", "addons/stock", "custom/catering", "custom/catering_pos"):
        _module(project / name)
    _module(project / "odoo" / "addons" / "base")
    (project / "custom" / "catering_notes").mkdir()
    (project / "odoo.conf").write_text(
        "[options]\naddons_path = ./addons, ./custom\n", encoding="utf-8"
    )
    return project


def test_modules_start_with_the_projects_own(addons: Path) -> None:
    assert complete_module("") == ["catering", "catering_pos"]


@pytest.mark.parametrize(
    ("typed", "expected"),
    [("cat", ["catering", "catering_pos"]), ("s", ["sale", "stock"]), ("ba", ["base"]), ("*", [])],
)
def test_modules_by_prefix(addons: Path, typed: str, expected: list[str]) -> None:
    assert complete_module(typed) == expected


def test_project_commands_with_what_they_run(project: Path) -> None:
    (project / ".orc.toml").write_text(
        '[commands]\nuc = "module upgrade catering"\ntc = "test catering"\n', encoding="utf-8"
    )
    assert complete_project_command("u") == [("uc", "module upgrade catering")]
    assert len(complete_project_command("")) == 2


def test_nothing_is_offered_outside_a_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert complete_module("s") == []
    assert complete_project_command("") == []


@pytest.mark.parametrize(
    "args",
    [
        ["exec", "missing.py"],
        ["db", "restore", "x", "missing.zip"],
        ["i18n", "import", "missing.po", "-l", "fr_FR"],
        ["scaffold", "x", "--path", "missing"],
        ["init", "--pre-commit", "missing"],
        ["exec", "."],
    ],
)
def test_bad_paths_are_usage_errors(project: Path, args: list[str]) -> None:
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 2
    assert "Invalid value" in result.output
