from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Annotated, Any

import typer

from odoo_rich_cli import ui
from odoo_rich_cli.core.context import Context, resolve_context
from odoo_rich_cli.core.process import tail
from odoo_rich_cli.core.project import ProjectError
from odoo_rich_cli.core.runner import ShellResult, capture_odoo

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


def with_root_options(
    ctx: typer.Context, config: str | None, database: str | None
) -> tuple[str | None, str | None]:
    """Options given on the subcommand win over the same options given before it."""
    root = ctx.find_root().obj or RootOptions()
    return config or root.config, database or root.database


@contextmanager
def exit_on_project_error() -> Iterator[None]:
    try:
        yield
    except ProjectError as e:
        ui.exit_with_error(str(e))


def resolve(
    ctx: typer.Context, config: str | None, database: str | None, *, need_db: bool = True
) -> Context:
    config, database = with_root_options(ctx, config, database)
    with exit_on_project_error():
        return resolve_context(config, database, need_db=need_db)


def require_odoo_version(c: Context) -> int:
    version = c.backend.odoo_version()
    if version is None:
        ui.exit_with_error("Cannot detect the Odoo version; run 'orc doctor'.")
    return version


def run_with_status(
    label: str, c: Context, action: Callable[[], ShellResult], target: str = ""
) -> ShellResult:
    with ui.status(label, c.database, target=target):
        return action()


def run_odoo_with_status(
    label: str, c: Context, args: Sequence[str], *, database: str = "", target: str = ""
) -> None:
    """Run odoo-bin ARGS and exit with its last output lines when it fails."""
    with exit_on_project_error(), ui.status(label, database or c.database, target=target):
        output = capture_odoo(c, args)
    if not output.ok:
        ui.exit_with_error(f"odoo-bin exited with code {output.code}:\n{tail(output.text)}")


def finish(result: ShellResult, *, show_traceback: bool = False) -> None:
    ui.show_result(result, show_traceback=show_traceback)
    if not result.success:
        raise typer.Exit(1)


def data_or_exit(result: ShellResult) -> Any:
    if not result.success:
        finish(result)
    return result.data


def show_data(result: ShellResult, as_json: bool, render: Callable[[Any, str], None]) -> None:
    data = data_or_exit(result)
    if as_json:
        ui.print_json(data)
    else:
        render(data, result.message)
