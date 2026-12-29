import json
import socket
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from odoo_rich_cli.cli import app
from odoo_rich_cli.cli.dev import parse_params, requested_port
from odoo_rich_cli.core.context import Context
from odoo_rich_cli.core.runner import ShellResult, load_script

runner = CliRunner()
OK = ShellResult(True, "ok")


def invoke(*args: str, input: str | None = None) -> Any:
    return runner.invoke(app, list(args), input=input)


def capture_ctx() -> tuple[list[Context], Callable[..., ShellResult]]:
    seen: list[Context] = []

    def fake(ctx: Context, *_: Any, **__: Any) -> ShellResult:
        seen.append(ctx)
        return ShellResult(True, "ok", data=[])

    return seen, fake


# --- global options (regression: root -c/-d used to be ignored) ---


def test_root_database_option_reaches_subcommand(project: Path) -> None:
    seen, fake = capture_ctx()
    with patch("odoo_rich_cli.cli.module.ops.module_list", fake):
        result = invoke("-d", "from_root", "module", "list")
    assert result.exit_code == 0, result.output
    assert seen[0].database == "from_root"


def test_subcommand_option_wins_over_root(project: Path) -> None:
    seen, fake = capture_ctx()
    with patch("odoo_rich_cli.cli.module.ops.module_list", fake):
        invoke("-d", "from_root", "module", "list", "-d", "from_sub")
    assert seen[0].database == "from_sub"


def test_root_config_option_is_used(project: Path) -> None:
    result = invoke("-c", "missing.conf", "module", "list")
    assert result.exit_code == 1
    assert "Config file not found" in result.output


def test_version() -> None:
    result = invoke("--version")
    assert result.exit_code == 0
    assert "orc 0.1.0" in result.output


# --- modules ---


def test_module_install_passes_all_names(project: Path) -> None:
    with patch("odoo_rich_cli.cli.module.ops.module_action", return_value=OK) as action:
        result = invoke("module", "install", "sale", "stock")
    assert result.exit_code == 0, result.output
    assert action.call_args.args[1:] == ("install", ["sale", "stock"])


def test_failed_operation_exits_non_zero(project: Path) -> None:
    failed = ShellResult(False, "Module(s) not found: typo")
    with patch("odoo_rich_cli.cli.module.ops.module_action", return_value=failed):
        result = invoke("module", "upgrade", "typo")
    assert result.exit_code == 1
    assert "typo" in result.output


def test_module_list_filters_are_exclusive(project: Path) -> None:
    result = invoke("module", "list", "--installed", "--uninstalled")
    assert result.exit_code == 1


def test_markup_in_odoo_messages_is_not_interpreted(project: Path) -> None:
    failed = ShellResult(False, "[/bold] broken ['sale']")
    with patch("odoo_rich_cli.cli.module.ops.module_action", return_value=failed):
        result = invoke("module", "install", "sale")
    assert "['sale']" in result.output


# --- databases ---


def test_db_drop_refuses_connected_database(project: Path) -> None:
    result = invoke("db", "drop", "test_db", "--yes")
    assert result.exit_code == 1
    assert "connects to" in result.output


def test_db_list_works_without_database(project: Path) -> None:
    (project / "odoo.conf").write_text("[options]\n")
    with patch("odoo_rich_cli.cli.db.ops.db_list", return_value=ShellResult(True, "1", ["a"])):
        result = invoke("db", "list")
    assert result.exit_code == 0, result.output


def test_db_backup_uses_absolute_output(project: Path) -> None:
    with patch("odoo_rich_cli.cli.db.ops.db_backup", return_value=OK) as backup:
        invoke("db", "backup", "test_db", "-o", "out.zip")
    assert backup.call_args.args[2] == project / "out.zip"


# --- users ---


def test_reset_password_prompts_hidden(project: Path) -> None:
    with patch("odoo_rich_cli.cli.user.ops.reset_password", return_value=OK) as reset:
        result = invoke("user", "reset-password", "-u", "demo", input="s3cret\ns3cret\n")
    assert result.exit_code == 0, result.output
    assert reset.call_args.args[1:] == ("demo", "s3cret")
    assert "s3cret" not in result.output


# --- odoo-bin passthrough commands (real subprocess, fake odoo-bin) ---


def test_run_passes_extra_arguments(project: Path, odoo_log: Callable[[], dict[str, Any]]) -> None:
    with patch("odoo_rich_cli.cli.dev.port_in_use", return_value=False):
        result = invoke("run", "--dev", "all")
    assert result.exit_code == 0, result.output
    log = odoo_log()
    assert log["args"] == ["-c", str(project / "odoo.conf"), "-d", "test_db", "--dev", "all"]
    assert Path(log["cwd"]) == project


def test_scaffold_calls_odoo_bin(project: Path, odoo_log: Callable[[], dict[str, Any]]) -> None:
    result = invoke("scaffold", "my_module")
    assert result.exit_code == 0, result.output
    assert odoo_log()["args"] == ["scaffold", "my_module", str(project)]


@pytest.mark.parametrize("name", ["my-module", "1module", "class"])
def test_scaffold_rejects_invalid_names(project: Path, name: str) -> None:
    result = invoke("scaffold", name)
    assert result.exit_code == 1
    assert "not a valid module name" in result.output


def test_exec_runs_script_end_to_end(project: Path) -> None:
    script = project / "script.py"
    script.write_text('_result = {"ok": True, "message": "ran on " + env.cr.dbname}\n')
    result = invoke("exec", str(script))
    assert result.exit_code == 0, result.output
    assert "ran on test_db" in result.output


def test_exec_shows_traceback_on_failure(project: Path) -> None:
    script = project / "script.py"
    script.write_text("def f():\n    raise ValueError('bad input')\nf()\n")
    result = invoke("exec", str(script))
    assert result.exit_code == 1
    assert "bad input" in result.output
    assert "Traceback" in result.output


# --- test command ---


def _states(states: dict[str, str]) -> ShellResult:
    return ShellResult(True, "states", data=states)


def test_test_requires_install_flag_for_uninstalled(project: Path) -> None:
    with patch(
        "odoo_rich_cli.cli.dev.ops.module_states", return_value=_states({"sale": "uninstalled"})
    ):
        result = invoke("test", "sale")
    assert result.exit_code == 1
    assert "--install" in result.output


def test_test_rejects_unknown_modules(project: Path) -> None:
    with patch("odoo_rich_cli.cli.dev.ops.module_states", return_value=_states({})):
        result = invoke("test", "typo")
    assert result.exit_code == 1
    assert "not found: typo" in result.output


def test_test_builds_odoo_arguments(project: Path, odoo_log: Callable[[], dict[str, Any]]) -> None:
    states = _states({"sale": "installed", "stock": "uninstalled"})
    with patch("odoo_rich_cli.cli.dev.ops.module_states", return_value=states):
        result = invoke("test", "sale", "stock", "--install", "--tags", "/sale")
    assert result.exit_code == 0, result.output
    args = odoo_log()["args"]
    assert args[args.index("-i") + 1] == "stock"
    assert args[args.index("-u") + 1] == "sale"
    assert args[args.index("--test-tags") + 1] == "/sale"
    assert {"--test-enable", "--stop-after-init", "--no-http"} <= set(args)


def test_test_failure_exit_code(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_ODOO_EXIT", "1")
    with patch(
        "odoo_rich_cli.cli.dev.ops.module_states", return_value=_states({"sale": "installed"})
    ):
        result = invoke("test", "sale")
    assert result.exit_code == 1
    assert "Tests failed" in result.output


# --- quality ---


def test_fmt_needs_targets(project: Path) -> None:
    result = invoke("fmt")
    assert result.exit_code == 1
    assert "custom_addons" in result.output


def test_fmt_rejects_unknown_module(project: Path) -> None:
    result = invoke("fmt", "nope")
    assert result.exit_code == 1


def test_init_creates_and_never_overwrites(project: Path) -> None:
    repo = project / "custom_addons"
    repo.mkdir()
    result = invoke("init", "--pre-commit", str(repo))
    assert result.exit_code == 0, result.output
    assert (project / ".orc.toml").is_file()
    assert 'target-version = "py310"' in (repo / "ruff.toml").read_text()
    pre_commit = (repo / ".pre-commit-config.yaml").read_text()
    assert "--valid-odoo-versions=17.0" in pre_commit
    assert "ruff-check" not in pre_commit

    (project / ".orc.toml").write_text("# mine\n")
    result = invoke("init")
    assert "Skipped" in result.output
    assert (project / ".orc.toml").read_text() == "# mine\n"


# --- doctor ---


def test_doctor_outside_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    result = invoke("doctor")
    assert result.exit_code == 1
    assert "Not an Odoo project" in result.output


# --- plain output ---

BOX_CHARS = set("\u256d\u2500\u2502\u250c+")


def test_no_command_prints_plain_help() -> None:
    result = invoke()
    assert "Usage: orc" in result.output
    assert "module" in result.output
    assert not BOX_CHARS & set(result.output.splitlines()[0])


def test_errors_are_one_plain_line(project: Path) -> None:
    result = invoke("module", "list", "--installed", "--uninstalled")
    assert result.exit_code == 1
    assert result.output.strip() == "Error: Use either --installed or --uninstalled, not both."


def test_success_is_one_plain_line(project: Path) -> None:
    with patch(
        "odoo_rich_cli.cli.module.ops.module_action",
        return_value=ShellResult(True, "sale installed."),
    ):
        result = invoke("module", "install", "sale")
    assert result.output.strip() == "sale installed."


def test_fmt_leaves_no_cache_and_targets_odoo_python(project: Path) -> None:
    module = project / "my_module"
    module.mkdir()
    with patch("odoo_rich_cli.cli.quality._uvx", return_value=0) as uvx:
        result = invoke("fmt", str(module))
    assert result.exit_code == 0, result.output
    args = uvx.call_args.args[0]
    assert args[:3] == ["ruff@0.17.8", "format", "--no-cache"]
    assert args[args.index("--target-version") + 1] == "py310"  # Odoo 17 fixture


def test_json_output_is_clean_utf8(project: Path) -> None:
    rows = [{"technical_name": "sale", "name": "مبيعات", "state": "installed", "version": "1"}]
    with patch(
        "odoo_rich_cli.cli.module.ops.module_list",
        return_value=ShellResult(True, "1 module(s) found.", data=rows),
    ):
        result = runner.invoke(app, ["module", "list", "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout_bytes.decode("utf-8")) == rows


def test_json_errors_stay_on_stderr(project: Path) -> None:
    failed = ShellResult(False, "Module 'x' not found in the database.")
    with patch("odoo_rich_cli.cli.module.ops.module_info", return_value=failed):
        result = runner.invoke(app, ["module", "info", "x", "--json"])
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "Error: Module 'x' not found" in result.stderr


# --- arguments passed on to Odoo ---


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ([], 8069),
        (["-p", "8070"], 8070),
        (["--http-port=8071"], 8071),
        (["--dev", "all", "--xmlrpc-port", "8072"], 8072),
        (["--stop-after-init"], None),
        (["--no-http"], None),
    ],
)
def test_requested_port(args: list[str], expected: int | None) -> None:
    assert requested_port(args, 8069) == expected


def test_parse_params() -> None:
    assert parse_params(["id=42", "name=Blue Sky", "ok=true", "ids=[1, 2]", 'q="7"']) == {
        "id": 42, "name": "Blue Sky", "ok": True, "ids": [1, 2], "q": "7",
    }  # fmt: skip
    with pytest.raises(ValueError, match="key=value"):
        parse_params(["oops"])
    with pytest.raises(ValueError, match="given twice"):
        parse_params(["a=1", "a=2"])


def test_exec_passes_params_to_the_script(project: Path) -> None:
    script = project / "s.py"
    script.write_text('_result = {"ok": True, "message": "id=%s" % params["partner_id"]}\n')
    result = invoke("exec", str(script), "--param", "partner_id=42")
    assert result.exit_code == 0, result.output
    assert "id=42" in result.output


def test_run_refuses_a_busy_port(project: Path) -> None:
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        port = server.getsockname()[1]
        (project / "odoo.conf").write_text(f"[options]\ndb_name = test_db\nhttp_port = {port}\n")
        result = invoke("run")
    assert result.exit_code == 1
    assert f"Port {port} is in use" in result.output


def test_upgrade_needs_names_or_outdated(project: Path) -> None:
    assert invoke("module", "upgrade").exit_code == 1
    assert invoke("module", "upgrade", "sale", "--outdated").exit_code == 1


def test_upgrade_outdated_upgrades_only_those(project: Path) -> None:
    rows = [{"name": "sale", "installed": "1", "available": "2"}]
    with (
        patch(
            "odoo_rich_cli.cli.module.ops.module_outdated",
            return_value=ShellResult(True, "1", rows),
        ),
        patch("odoo_rich_cli.cli.module.ops.module_action", return_value=OK) as action,
    ):
        result = invoke("module", "upgrade", "--outdated")
    assert result.exit_code == 0, result.output
    assert action.call_args.args[1:] == ("upgrade", ["sale"])


def test_upgrade_outdated_with_nothing_to_do(project: Path) -> None:
    with (
        patch(
            "odoo_rich_cli.cli.module.ops.module_outdated", return_value=ShellResult(True, "0", [])
        ),
        patch("odoo_rich_cli.cli.module.ops.module_action") as action,
    ):
        result = invoke("module", "upgrade", "--outdated")
    assert "Nothing to upgrade." in result.output
    action.assert_not_called()


def test_backup_without_filestore(project: Path) -> None:
    with patch("odoo_rich_cli.cli.db.ops.db_backup", return_value=OK) as backup:
        invoke("db", "backup", "test_db", "--no-filestore")
    assert backup.call_args.args[2].suffix == ".dump"
    assert backup.call_args.kwargs == {"filestore": False}


def test_restore_safe_is_a_neutralized_copy(project: Path) -> None:
    dump = project / "x.dump"
    dump.write_bytes(b"x")
    with patch("odoo_rich_cli.cli.db.ops.db_restore", return_value=OK) as restore:
        invoke("db", "restore", "copy_db", str(dump), "--safe")
    assert restore.call_args.kwargs == {"copy": True, "neutralize": True}


def test_cancelled_tests_do_not_count_as_passed(project: Path) -> None:
    with (
        patch(
            "odoo_rich_cli.cli.dev.ops.module_states", return_value=_states({"sale": "installed"})
        ),
        patch("odoo_rich_cli.cli.dev.attach_odoo", return_value=130),
    ):
        result = invoke("test", "sale")
    assert result.exit_code == 130
    assert "passed" not in result.output


@pytest.mark.parametrize(
    ("args", "scripts"),
    [
        (("backup", "a"), ["db_management_allowed", "db_backup"]),
        (("restore", "a", "odoo.conf"), ["db_management_allowed", "db_restore"]),
        (("duplicate", "a", "b"), ["db_management_allowed", "db_duplicate"]),
        (("drop", "a", "-y"), ["db_management_allowed", "db_drop"]),
        (("list",), ["db_list"]),
    ],
)
def test_only_commands_that_change_databases_check_list_db(
    project: Path, args: tuple[str, ...], scripts: list[str]
) -> None:
    failed = ShellResult(False, "stop")
    with patch("odoo_rich_cli.core.operations.run_script", return_value=failed) as run:
        invoke("db", *args)
    assert run.call_args.args[1] == "".join(load_script(name) for name in scripts)
