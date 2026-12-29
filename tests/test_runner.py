import ast
from dataclasses import replace
from importlib.resources import files

import pytest

from odoo_rich_cli.core.context import Context
from odoo_rich_cli.core.process import Output
from odoo_rich_cli.core.runner import SENTINEL, load_script, parse_output, run_script

SCRIPTS = sorted(
    p.name[:-3]
    for p in files("odoo_rich_cli.odoo_scripts").iterdir()
    if p.name.endswith(".py") and p.name != "__init__.py"
)


@pytest.mark.parametrize("name", SCRIPTS)
def test_odoo_scripts_parse_on_oldest_supported_python(name: str) -> None:
    # Odoo 14 runs on Python 3.6; 3.7 is the oldest grammar ast can check and is equivalent here.
    ast.parse(load_script(name), feature_version=(3, 7))


def test_result_dict_is_returned(ctx: Context) -> None:
    result = run_script(ctx, '_result = {"ok": True, "message": "hi", "data": [1, 2]}')
    assert result.success
    assert result.message == "hi"
    assert result.data == [1, 2]


def test_script_without_result_reports_done(ctx: Context) -> None:
    result = run_script(ctx, "x = 1")
    assert result.success
    assert result.message == "Done."


def test_non_dict_result_becomes_data(ctx: Context) -> None:
    result = run_script(ctx, "_result = [1, 2, 3]")
    assert result.success
    assert result.data == [1, 2, 3]


def test_exception_message_and_traceback(ctx: Context) -> None:
    result = run_script(ctx, "raise ValueError('boom')")
    assert not result.success
    assert result.message == "boom"
    assert "ValueError" in result.traceback


def test_odoo14_style_exception_shows_first_argument(ctx: Context) -> None:
    # Odoo 14 UserError carries (message, value) in args; str() would show the tuple.
    result = run_script(ctx, "raise Exception('Module not found', '')")
    assert result.message == "Module not found"


def test_exception_without_message_uses_type_name(ctx: Context) -> None:
    result = run_script(ctx, "raise KeyError()")
    assert result.message == "KeyError"


def test_non_serializable_values_are_stringified(ctx: Context) -> None:
    payload = "import datetime\n_result = {'ok': True, 'message': 'm', 'data': datetime.date(2026, 12, 21)}"
    result = run_script(ctx, payload)
    assert result.success
    assert result.data == "2026-12-21"


def test_unserializable_result_reports_the_real_cause(ctx: Context) -> None:
    payload = "a = []\na.append(a)\n_result = {'ok': True, 'message': 'm', 'data': a}"
    result = run_script(ctx, payload)
    assert not result.success
    assert "not JSON serializable" in result.message


def test_user_script_is_not_modified(ctx: Context) -> None:
    payload = 'from __future__ import annotations\ntext = """line1\n    line2"""\n_result = {"ok": True, "message": text}'
    result = run_script(ctx, payload)
    assert result.success, result.message
    assert result.message == "line1\n    line2"


@pytest.mark.parametrize(
    "value", ["it's", 'say "hi"', "back\\slash", 'x"); import os #', "café 日本"]
)
def test_params_cannot_break_out_of_the_script(ctx: Context, value: str) -> None:
    result = run_script(ctx, "_result = {'ok': True, 'message': params['v']}", {"v": value})
    assert result.success, result.message
    assert result.message == value


def test_missing_env_is_reported_when_needed(ctx: Context) -> None:
    result = run_script(replace(ctx, database=""), "x = env")
    assert not result.success
    assert "No database loaded" in result.message


def test_env_not_required_for_db_operations(ctx: Context) -> None:
    result = run_script(
        replace(ctx, database=""), "_result = {'ok': True, 'message': 'no env'}", needs_env=False
    )
    assert result.success


def test_connected_database_is_passed(ctx: Context) -> None:
    result = run_script(ctx, "_result = {'ok': True, 'message': env.cr.dbname}")
    assert result.message == "test_db"


def test_last_sentinel_wins_over_printed_ones() -> None:
    stdout = f'{SENTINEL}{{"ok": false, "message": "fake"}}\n{SENTINEL}{{"ok": true, "message": "real"}}\n'
    assert parse_output(Output(0, stdout, "")).message == "real"


def test_no_result_shows_stderr_tail() -> None:
    stderr = "\n".join(f"line {i}" for i in range(50))
    result = parse_output(Output(1, "", stderr))
    assert not result.success
    assert result.message.splitlines()[0] == "line 30"
    assert result.message.splitlines()[-1] == "line 49"


def test_no_output_at_all_reports_exit_code() -> None:
    result = parse_output(Output(3, "", ""))
    assert not result.success
    assert "exited with code 3" in result.message


@pytest.mark.parametrize("name", SCRIPTS)
def test_odoo_scripts_avoid_python_37_subprocess_arguments(name: str) -> None:
    # Odoo 14 still runs on 3.6, and ruff's own fixes have introduced `text=` here before.
    for node in ast.walk(ast.parse(load_script(name))):
        if isinstance(node, ast.keyword):
            assert node.arg not in ("text", "capture_output")
