import json
import keyword
from pathlib import Path
from typing import Annotated, Any

import typer

from odoo_rich_cli import ui
from odoo_rich_cli.cli._common import (
    ConfigOpt,
    DatabaseOpt,
    exit_if_failed,
    finish,
    port_in_use,
    resolve,
    run_with_status,
)
from odoo_rich_cli.cli._complete import complete_module
from odoo_rich_cli.core import operations as ops
from odoo_rich_cli.core.backend import DockerBackend
from odoo_rich_cli.core.context import Context
from odoo_rich_cli.core.project import ProjectError, find_project, resolve_interpreter
from odoo_rich_cli.core.runner import run_command, run_odoo

CANCELLED = 130


def _conn_args(c: Context) -> list[str]:
    args = c.backend.config_args()
    if c.database:
        args += ["-d", c.database]
    return args


def _run(cmd: list[str], cwd: Path) -> int:
    try:
        return run_command(cmd, cwd)
    except ProjectError as e:
        ui.exit_with_error(str(e))


def _run_odoo(c: Context, args: list[str]) -> int:
    try:
        return run_odoo(c, args)
    except ProjectError as e:
        ui.exit_with_error(str(e))


def _exit_with_code(code: int) -> None:
    if code == CANCELLED:
        ui.console.print("Stopped.", style="dim")
        return
    if code != 0:
        raise typer.Exit(code)


def run(ctx: typer.Context, config: ConfigOpt = None, database: DatabaseOpt = None) -> None:
    """Start the Odoo server. Extra arguments go to odoo-bin.

    Example: orc run --dev all -u sale -- --workers=0
    """
    c = resolve(ctx, config, database, need_db=False)
    if isinstance(c.backend, DockerBackend):
        if ctx.args:
            ui.exit_with_error(
                "In Docker mode the server runs as the compose service; put odoo-bin arguments "
                "in the compose file. Running it without them: orc run"
            )
        _exit_with_code(_run(c.backend.serve_command(), c.backend.cwd))
        return
    if c.conf is not None:
        port = requested_port(ctx.args, c.conf.http_port)
        if port is not None and port_in_use(port):
            ui.exit_with_error(
                f"Port {port} is in use (Odoo already running?). Stop it, or pass --http-port."
            )
    _exit_with_code(_run_odoo(c, [*_conn_args(c), *ctx.args]))


_PORT_FLAGS = ("-p", "--http-port", "--xmlrpc-port")
_NO_SERVER_FLAGS = ("--no-http", "--stop-after-init")


def requested_port(args: list[str], default: int) -> int | None:
    """The HTTP port odoo-bin will bind for these arguments; None when it binds none."""
    if any(arg in _NO_SERVER_FLAGS for arg in args):
        return None
    port = str(default)
    for i, arg in enumerate(args):
        if arg in _PORT_FLAGS and i + 1 < len(args):
            port = args[i + 1]
        elif "=" in arg and arg.split("=", 1)[0] in _PORT_FLAGS:
            port = arg.split("=", 1)[1]
    return int(port) if port.isdigit() else None


def shell(ctx: typer.Context, config: ConfigOpt = None, database: DatabaseOpt = None) -> None:
    """Open an interactive odoo-bin shell on the configured database."""
    c = resolve(ctx, config, database)
    _exit_with_code(_run_odoo(c, ["shell", *_conn_args(c), "--no-http"]))


def exec_script(
    ctx: typer.Context,
    file: Annotated[
        Path,
        typer.Argument(exists=True, dir_okay=False, help="Python file to run; `env` is available."),
    ],
    param: Annotated[
        list[str] | None,
        typer.Option(
            "--param",
            help="key=value, available to the script as params['key']. "
            "JSON values (42, true, [1, 2]) are parsed; anything else stays text. Repeatable.",
        ),
    ] = None,
    config: ConfigOpt = None,
    database: DatabaseOpt = None,
) -> None:
    """Run a Python script inside odoo-bin shell. Set `_result` to report back."""
    source = file.read_text(encoding="utf-8")
    try:
        params = parse_params(param or [])
    except ValueError as e:
        ui.exit_with_error(str(e))

    c = resolve(ctx, config, database)
    result = run_with_status(
        "Running", c, lambda: ops.exec_file(c, source, params), target=file.name
    )
    finish(result, show_traceback=True)


def parse_params(items: list[str]) -> dict[str, Any]:
    params: dict[str, Any] = {}
    for item in items:
        key, sep, value = item.partition("=")
        key = key.strip()
        if not sep or not key:
            raise ValueError(f"--param needs key=value, got '{item}'.")
        if key in params:
            raise ValueError(f"--param '{key}' given twice.")
        try:
            params[key] = json.loads(value)
        except json.JSONDecodeError:
            params[key] = value
    return params


def test(
    ctx: typer.Context,
    modules: Annotated[
        list[str],
        typer.Argument(help="Modules whose tests to run.", autocompletion=complete_module),
    ],
    tags: Annotated[
        str | None, typer.Option("--tags", help="Value for odoo-bin --test-tags.")
    ] = None,
    install: Annotated[
        bool, typer.Option("--install", help="Install modules that are not installed yet.")
    ] = False,
    config: ConfigOpt = None,
    database: DatabaseOpt = None,
) -> None:
    """Run module tests (odoo-bin --test-enable --stop-after-init)."""
    c = resolve(ctx, config, database)
    states = run_with_status("Checking modules", c, lambda: ops.module_states(c, modules))
    exit_if_failed(states)
    found: dict[str, str] = states.data or {}

    missing = [m for m in modules if m not in found]
    if missing:
        ui.exit_with_error(
            f"Module(s) not found: {', '.join(missing)}. Run 'orc module update-list' first."
        )
    not_installed = [m for m in modules if found[m] != "installed"]
    if not_installed and not install:
        ui.exit_with_error(
            f"Not installed: {', '.join(not_installed)}. Pass --install to install and test them."
        )

    args = [*_conn_args(c), "--test-enable", "--stop-after-init", "--no-http"]
    if not_installed:
        args += ["-i", ",".join(not_installed)]
    installed = [m for m in modules if m not in not_installed]
    if installed:
        args += ["-u", ",".join(installed)]
    if tags:
        args += ["--test-tags", tags]

    code = _run_odoo(c, args)
    if code == CANCELLED:
        _exit_with_code(code)
        return
    if code != 0:
        ui.exit_with_error(f"Tests failed or modules failed to load (odoo-bin exit code {code}).")
    ui.show_success("All tests passed.")


def scaffold(
    name: Annotated[str, typer.Argument(help="Technical name of the new module.")],
    path: Annotated[
        Path, typer.Option("--path", "-p", exists=True, file_okay=False, help="Parent directory.")
    ] = Path("."),
    template: Annotated[
        str | None, typer.Option("--template", "-t", help="odoo-bin scaffold template.")
    ] = None,
) -> None:
    """Create a module skeleton with odoo-bin scaffold."""
    if not name.isidentifier() or keyword.iskeyword(name):
        ui.exit_with_error(
            f"'{name}' is not a valid module name. Use letters, digits and underscores, "
            "not starting with a digit."
        )
    dest = path.resolve()
    if (dest / name).exists():
        ui.exit_with_error(f"Already exists: {dest / name}")

    try:
        project = find_project()
        if project.is_docker or project.odoo_bin is None:
            ui.exit_with_error(
                "scaffold needs a local odoo-bin; in Docker mode the container's paths are unknown."
            )
        python = resolve_interpreter(project)
    except ProjectError as e:
        ui.exit_with_error(str(e))

    args = ["scaffold", *(["-t", template] if template else []), name, str(dest)]
    code = _run([str(python.path), str(project.odoo_bin), *args], project.root)
    if code != 0:
        ui.exit_with_error(f"odoo-bin scaffold failed (exit code {code}).")
    ui.show_success(f"Module created at {dest / name}")


def register(app: typer.Typer) -> None:
    app.command("run", context_settings={"allow_extra_args": True, "ignore_unknown_options": True})(
        run
    )
    app.command("shell")(shell)
    app.command("exec")(exec_script)
    app.command("test")(test)
    app.command("scaffold")(scaffold)
