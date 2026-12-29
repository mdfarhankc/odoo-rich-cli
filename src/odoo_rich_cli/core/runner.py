import json
import re
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from importlib.resources import files
from pathlib import Path
from typing import Any

from odoo_rich_cli.core.backend import child_env, explain_docker_failure
from odoo_rich_cli.core.context import Context
from odoo_rich_cli.core.project import ProjectError

SENTINEL = "__ORC_RESULT__:"
FAILURE_TAIL_LINES = 20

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

    cmd = ctx.backend.command(args)
    try:
        proc = subprocess.run(
            cmd,
            input=build_wrapper(payload, params or {}, needs_env=needs_env),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            cwd=ctx.backend.cwd,
            env=child_env(),
        )
    except FileNotFoundError:
        return ShellResult(False, f"Cannot run {cmd[0]}: not found.")
    result = parse_output(proc.stdout, proc.stderr, proc.returncode)
    if not result.success and (hint := explain_docker_failure(proc.stderr)):
        return ShellResult(False, hint)
    if not result.success and _SCHEMA_BEHIND_RE.search(result.message):
        return replace(result, message=f"{_last_line(result.message)}\n{SCHEMA_BEHIND_HINT}")
    return result


def _last_line(text: str) -> str:
    """The exception line of a traceback, without PostgreSQL's LINE/caret context."""
    lines = [line for line in text.splitlines() if _SCHEMA_BEHIND_RE.search(line)]
    return lines[-1].strip() if lines else text


def run_odoo(ctx: Context, args: Sequence[str]) -> int:
    """Run Odoo attached to the terminal. Returns its exit code."""
    tty = sys.stdin.isatty() and sys.stdout.isatty()
    return run_command(ctx.backend.command(args, tty=tty), ctx.backend.cwd)


def run_captured(ctx: Context, args: Sequence[str]) -> tuple[int, str]:
    """Run Odoo with output captured. Returns (exit code, stdout and stderr)."""
    cmd = ctx.backend.command(args)
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            cwd=ctx.backend.cwd,
            env=child_env(),
        )
    except FileNotFoundError:
        raise ProjectError(f"Cannot run {cmd[0]}: not found.") from None
    if proc.returncode != 0 and (hint := explain_docker_failure(proc.stderr)):
        raise ProjectError(hint)
    return proc.returncode, proc.stdout + proc.stderr


def tail(output: str, lines: int = FAILURE_TAIL_LINES) -> str:
    return "\n".join(output.strip().splitlines()[-lines:])


def run_command(cmd: Sequence[str], cwd: Path) -> int:
    """Run a command attached to the terminal. Returns its exit code, 130 on Ctrl+C."""
    try:
        return subprocess.run(list(cmd), cwd=cwd, env=child_env()).returncode
    except FileNotFoundError:
        raise ProjectError(f"Cannot run {cmd[0]}: not found.") from None
    except KeyboardInterrupt:
        return 130


def parse_output(stdout: str, stderr: str, return_code: int) -> ShellResult:
    for line in reversed(stdout.splitlines()):
        if not line.startswith(SENTINEL):
            continue
        try:
            parsed = json.loads(line[len(SENTINEL) :])
        except json.JSONDecodeError:
            break
        return ShellResult(
            success=bool(parsed.get("ok")),
            message=str(parsed.get("message", "")),
            data=parsed.get("data"),
            traceback=str(parsed.get("traceback", "")),
        )

    output = stderr.strip() or stdout.strip()
    tail = "\n".join(output.splitlines()[-FAILURE_TAIL_LINES:])
    return ShellResult(
        success=False,
        message=tail or f"odoo-bin exited with code {return_code} and produced no result.",
    )
