"""Install and upgrade through real subprocesses against the fake odoo-bin."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from odoo_rich_cli.cli import app

runner = CliRunner()
FakeDb = Callable[..., None]
Log = Callable[[], dict[str, Any]]


def invoke(*args: str) -> Any:
    return runner.invoke(app, list(args))


def test_upgrade_works_when_code_has_columns_the_database_lacks(
    fake_db: FakeDb, odoo_log: Log
) -> None:
    # Regression: upgrading through odoo-bin shell crashed on startup with UndefinedColumn.
    fake_db({"catering": "installed"}, schema_behind=True)
    result = invoke("module", "upgrade", "catering")
    assert result.exit_code == 0, result.output
    assert result.output.strip() == "catering upgraded."
    args = odoo_log()["args"]
    assert args[args.index("-u") + 1] == "catering"
    assert args[args.index("-d") + 1] == "test_db"
    assert {"--stop-after-init", "--no-http"} <= set(args)


def test_other_commands_explain_a_pending_upgrade(project: Path, fake_db: FakeDb) -> None:
    fake_db({"catering": "installed"}, schema_behind=True)
    result = invoke("cron", "list")
    assert result.exit_code == 1
    assert "column res_partner.new_field does not exist" in result.output
    assert "orc module upgrade" in result.output
    assert "Traceback" not in result.output


def test_install_skips_installed(fake_db: FakeDb, odoo_log: Log) -> None:
    fake_db({"sale": "installed", "stock": "uninstalled"})
    result = invoke("module", "install", "sale", "stock")
    assert result.output.strip() == "stock installed. Already installed: sale."
    args = odoo_log()["args"]
    assert args[args.index("-i") + 1] == "stock"


@pytest.mark.parametrize(
    ("args", "error"),
    [
        (("install", "typo"), "not found: typo"),
        (("install", "hr"), "Not installable: hr"),
        (("upgrade", "sale", "stock"), "cannot upgrade: stock"),
    ],
)
def test_invalid_requests_never_reach_odoo(
    project: Path, fake_db: FakeDb, args: tuple[str, ...], error: str
) -> None:
    fake_db({"sale": "installed", "stock": "uninstalled", "hr": "uninstallable"})
    result = invoke("module", *args)
    assert result.exit_code == 1
    assert error in result.output
    assert not (project / "odoo-bin.log").exists()


def test_failed_upgrade_shows_odoo_error(fake_db: FakeDb, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_db({"sale": "installed"})
    monkeypatch.setenv("FAKE_ODOO_EXIT", "1")
    result = invoke("module", "upgrade", "sale")
    assert result.exit_code == 1
    assert "while parsing views.xml" in result.output
    assert "may already be changed" in result.output


def test_module_odoo_silently_skipped_is_a_failure(
    fake_db: FakeDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    # odoo-bin exits 0 when it skips a module, e.g. for a missing dependency.
    fake_db({"stock": "uninstalled"})
    monkeypatch.setenv("FAKE_ODOO_SKIPS", "stock")
    result = invoke("module", "install", "stock")
    assert result.exit_code == 1
    assert "without completing: stock (uninstalled)" in result.output
