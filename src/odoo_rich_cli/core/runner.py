import json
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from importlib.resources import files
from typing import Any

from odoo_rich_cli.core.backend import explain_docker_failure
from odoo_rich_cli.core.context import Context
from odoo_rich_cli.core.process import Output, attach, capture, tail
from odoo_rich_cli.core.project import ProjectError

SENTINEL = "__ORC_RESULT__:"

_SCHEMA_BEHIND_RE = re.compile(r"(column|relation) \S+ does not exist")
SCHEMA_BEHIND_HINT = (
    "The code expects columns or tables this database does not have. If you just updated the "
    "code, upgrade the changed modules first: orc module upgrade MODULE (or --outdated)."
)

# Runs under the project's Odoo interpreter (Python 3.6+ for Odoo 14), so it must stay 3.6-compatible.
# odoo-bin shell exec()s stdin with a single dict, so globals() is the shell namespace with `env`.
_WRAPPER = """\
import json as _orc_json
import traceback as _orc_traceback
params = _orc_json.loads({params})
_result = None
try:
    if {needs_env} and "env" not in globals():
        raise Exception("No database loaded. Pass -d <database> or set db_name in odoo.conf.")
    exec(compile({payload}, "<orc>", "exec"), globals())
    if _result is None:
        _result = {{"ok": True, "message": "Done."}}
    elif not isinstance(_result, dict):
        _result = {{"ok": True, "message": "Done.", "data": _result}}
except Exception as _orc_error:
    _orc_args = _orc_error.args
    _result = {{
        "ok": False,
        "message": _orc_args[0] if _orc_args and isinstance(_orc_args[0], str) else str(_orc_error),
        "traceback": _orc_traceback.format_exc(),
    }}
    if not _result["message"]:
        _result["message"] = type(_orc_error).__name__
try:
    _orc_output = _orc_json.dumps(_result, default=str)
except (TypeError, ValueError) as _orc_error:
    _orc_output = _orc_json.dumps({{"ok": False, "message": "Result is not JSON serializable: %s" % _orc_error}})
print({sentinel} + _orc_output)
"""


@dataclass(frozen=True)
class ShellResult:
    success: bool
    message: str
    data: Any = None
    traceback: str = ""


def load_script(name: str) -> str:
    return files("odoo_rich_cli.odoo_scripts").joinpath(f"{name}.py").read_text(encoding="utf-8")


def build_wrapper(payload: str, params: Mapping[str, Any], *, needs_env: bool) -> str:
    # ascii() yields a pure-ASCII literal, so nothing in a value can break out of the string.
    return _WRAPPER.format(
        params=ascii(json.dumps(dict(params))),
        needs_env=needs_env,
        payload=ascii(payload),
        sentinel=ascii(SENTINEL),
    )


def run_script(
    ctx: Context,
    payload: str,
    params: Mapping[str, Any] | None = None,
    *,
    needs_env: bool = True,
) -> ShellResult:
    """Run a payload in odoo-bin shell.

    With needs_env=False no registry is loaded (-d "" also overrides db_name in odoo.conf).
    Such payloads work even when the code is ahead of the database schema, where the shell
    itself fails: it reads the current user on startup, including columns not created yet.
    """
    args = ["shell", *ctx.backend.config_args(), "--no-http"]
    if not needs_env:
        args += ["-d", ""]
    elif ctx.database:
        args += ["-d", ctx.database]

    wrapper = build_wrapper(payload, params or {}, needs_env=needs_env)
    try:
        output = capture_odoo(ctx, args, stdin=wrapper)
    except ProjectError as e:
        return ShellResult(False, str(e))
    result = parse_output(output)
    if not result.success and (error := _schema_error(result.message)):
        return replace(result, message=f"{error}\n{SCHEMA_BEHIND_HINT}")
    return result


def capture_odoo(ctx: Context, args: Sequence[str], *, stdin: str = "") -> Output:
    """Run odoo-bin ARGS with its output captured."""
    output = capture(ctx.backend.command(args), cwd=ctx.backend.cwd, stdin=stdin)
    if not output.ok and (hint := explain_docker_failure(output.stderr)):
        raise ProjectError(hint)
    return output


def attach_odoo(ctx: Context, args: Sequence[str]) -> int:
    """Run odoo-bin ARGS in the terminal. Returns its exit code."""
    tty = sys.stdin.isatty() and sys.stdout.isatty()
    return attach(ctx.backend.command(args, tty=tty), ctx.backend.cwd)


def parse_output(output: Output) -> ShellResult:
    for line in reversed(output.stdout.splitlines()):
        if not line.startswith(SENTINEL):
            continue
        try:
            parsed = json.loads(line.removeprefix(SENTINEL))
        except json.JSONDecodeError:
            break
        return ShellResult(
            success=bool(parsed.get("ok")),
            message=str(parsed.get("message", "")),
            data=parsed.get("data"),
            traceback=str(parsed.get("traceback", "")),
        )
    message = tail(output.stderr) or tail(output.stdout)
    return ShellResult(
        False, message or f"odoo-bin exited with code {output.code} and produced no result."
    )


def _schema_error(message: str) -> str | None:
    """The line about a missing column or table, without the traceback around it."""
    lines = [line for line in message.splitlines() if _SCHEMA_BEHIND_RE.search(line)]
    return lines[-1].strip() if lines else None
