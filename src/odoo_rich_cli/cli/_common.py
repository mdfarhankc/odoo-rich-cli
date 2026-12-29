import socket
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

import typer

from odoo_rich_cli import ui
from odoo_rich_cli.core.context import Context, resolve_context
from odoo_rich_cli.core.project import ProjectError
from odoo_rich_cli.core.runner import ShellResult

ConfigOpt = Annotated[
    str | None,
    typer.Option(
        "--config", "-c", help="Path to odoo.conf (default: from .orc.toml or ./odoo.conf)."
    ),
]
DatabaseOpt = Annotated[
    str | None,
    typer.Option("--database", "-d", help="Database name (overrides .orc.toml and odoo.conf)."),
]

JsonOpt = Annotated[bool, typer.Option("--json", help="Print the result as JSON.")]


@dataclass(frozen=True)
class RootOptions:
    config: str | None = None
    database: str | None = None


def resolve(
    ctx: typer.Context,
    config: str | None,
    database: str | None,
    *,
    need_db: bool = True,
) -> Context:
    """Options given on the subcommand win over the same options given before it."""
    root = ctx.find_root().obj
    if not isinstance(root, RootOptions):
        root = RootOptions()
    try:
        return resolve_context(config or root.config, database or root.database, need_db=need_db)
    except ProjectError as e:
        ui.exit_with_error(str(e))


def run_with_status(
    label: str, ctx: Context, action: Callable[[], ShellResult], target: str = ""
) -> ShellResult:
    with ui.status(label, ctx.database, target=target):
        return action()


def finish(result: ShellResult, *, show_traceback: bool = False) -> None:
    ui.show_result(result, show_traceback=show_traceback)
    if not result.success:
        raise typer.Exit(1)


def exit_if_failed(result: ShellResult) -> None:
    if not result.success:
        finish(result)


def port_in_use(port: int) -> bool:
    """True when something on this machine accepts connections on `port`."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False
