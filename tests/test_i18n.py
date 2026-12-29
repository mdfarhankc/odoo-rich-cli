from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from odoo_rich_cli.cli import app
from odoo_rich_cli.core.i18n import (
    export_args,
    export_filename,
    export_suffix,
    loadlang_args,
)
from odoo_rich_cli.core.runner import ShellResult

runner = CliRunner()
CONF = ["-c", "odoo.conf"]


@pytest.mark.parametrize("version", [14, 16, 18])
def test_export_uses_server_options_before_19(version: int) -> None:
    assert export_args(version, CONF, "db", "sale", "ar_001", "/t/x.po") == [
        "-c", "odoo.conf", "-d", "db", "--no-http",
        "--i18n-export=/t/x.po", "--modules=sale", "-l", "ar_001",
    ]  # fmt: skip
    assert "-l" not in export_args(version, CONF, "db", "sale", None, "/t/x.po")


def test_export_uses_i18n_command_from_19() -> None:
    assert export_args(19, CONF, "db", "sale", "ar_001", "/t/x.po") == [
        "i18n", "export", "-c", "odoo.conf", "-d", "db", "-l", "ar_001", "-o", "/t/x.po", "sale",
    ]  # fmt: skip
    template = export_args(19, CONF, "db", "sale", None, "/t/x.pot")
    assert "-l" not in template
    assert "--no-http" not in template  # the i18n command adds it itself


def test_loadlang_by_version() -> None:
    assert loadlang_args(14, CONF, "db", ["ar_001", "fr_FR"])[-2:] == [
        "--load-language=ar_001,fr_FR", "--stop-after-init",
    ]  # fmt: skip
    assert loadlang_args(19, CONF, "db", ["ar_001"])[:2] == ["i18n", "loadlang"]
    assert loadlang_args(19, CONF, "db", ["ar_001"])[-2:] == ["-l", "ar_001"]


def test_template_suffix_and_names() -> None:
    assert export_suffix(14, None) == ".po"  # 14.0 has no pot format
    assert export_suffix(19, None) == ".pot"
    assert export_filename("sale", "ar") == "ar.po"
    assert export_filename("sale", None) == "sale.pot"


def test_export_writes_into_the_module_i18n_folder(
    project: Path, odoo_log: Callable[[], dict[str, Any]]
) -> None:
    module = project / "custom" / "my_mod"
    module.mkdir(parents=True)
    checked = ShellResult(
        True,
        "ok",
        data={"modules": {"my_mod": str(module)}, "langs": [{"code": "ar_001", "iso_code": "ar"}]},
    )
    with patch("odoo_rich_cli.cli.i18n.ops.i18n_check", return_value=checked):
        result = runner.invoke(app, ["i18n", "export", "my_mod", "-l", "ar_001"])
    assert result.exit_code == 0, result.output
    assert (module / "i18n" / "ar.po").read_text() == 'msgid ""\n'
    assert "Created" in result.output
    assert "--modules=my_mod" in odoo_log()["args"]


def test_export_reports_precheck_errors(project: Path) -> None:
    failed = ShellResult(
        False, "Language 'ar_001' is not installed. Install it first: orc i18n loadlang ar_001"
    )
    with patch("odoo_rich_cli.cli.i18n.ops.i18n_check", return_value=failed):
        result = runner.invoke(app, ["i18n", "export", "sale", "-l", "ar_001"])
    assert result.exit_code == 1
    assert "orc i18n loadlang ar_001" in result.output


def test_output_with_several_modules_is_refused(project: Path) -> None:
    result = runner.invoke(app, ["i18n", "export", "a", "b", "-o", "x.po"])
    assert result.exit_code == 1


def test_neutralize_refused_before_16(project: Path) -> None:
    (project / "odoo" / "release.py").write_text("version_info = (14, 0, 0, FINAL, 0, '')\n")
    result = runner.invoke(app, ["db", "neutralize", "copy_db", "--yes"])
    assert result.exit_code == 1
    assert "from Odoo 16.0" in result.output
    assert "orc cron off" in result.output


def test_neutralize_runs_odoo_bin(project: Path, odoo_log: Callable[[], dict[str, Any]]) -> None:
    result = runner.invoke(app, ["db", "neutralize", "copy_db", "--yes"])
    assert result.exit_code == 0, result.output
    assert odoo_log()["args"] == ["neutralize", "-c", str(project / "odoo.conf"), "-d", "copy_db"]


def test_neutralize_asks_first(project: Path) -> None:
    result = runner.invoke(app, ["db", "neutralize", "copy_db"], input="n\n")
    assert result.exit_code == 0
    assert "neutralized" not in result.output
