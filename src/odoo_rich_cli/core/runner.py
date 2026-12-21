import json
import os
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from importlib.resources import files
from typing import Any

from odoo_rich_cli.core.context import Context
from odoo_rich_cli.core.project import Interpreter, Project

SENTINEL = "__ORC_RESULT__:"
FAILURE_TAIL_LINES = 20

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


def odoo_command(project: Project, python: Interpreter, *args: str) -> list[str]:
    return [str(python.path), str(project.odoo_bin), *args]


def run_script(
    ctx: Context,
    payload: str,
    params: Mapping[str, Any] | None = None,
    *,
    needs_env: bool = True,
) -> ShellResult:
    args = ["shell", "-c", str(ctx.conf.path), "--no-http"]
    if ctx.database:
        args += ["-d", ctx.database]

    proc = subprocess.run(
        odoo_command(ctx.project, ctx.python, *args),
        input=build_wrapper(payload, params or {}, needs_env=needs_env),
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        cwd=ctx.project.root,
        env=_child_env(),
    )
    return parse_output(proc.stdout, proc.stderr, proc.returncode)


def run_odoo(ctx: Context, args: Sequence[str]) -> int:
    return run_attached(ctx.project, ctx.python, args)


def run_attached(project: Project, python: Interpreter, args: Sequence[str]) -> int:
    """Run odoo-bin attached to the terminal. Returns its exit code, 130 on Ctrl+C."""
    try:
        return subprocess.run(
            odoo_command(project, python, *args), cwd=project.root, env=_child_env()
        ).returncode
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


def _child_env() -> dict[str, str]:
    return {**os.environ, "PYTHONIOENCODING": "utf-8"}
