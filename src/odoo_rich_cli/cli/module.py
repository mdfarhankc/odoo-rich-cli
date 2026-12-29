from typing import Annotated

import typer

from odoo_rich_cli import ui
from odoo_rich_cli.cli._common import (
    ConfigOpt,
    DatabaseOpt,
    JsonOpt,
    exit_if_failed,
    finish,
    resolve,
    run_with_status,
)
from odoo_rich_cli.cli._complete import complete_module
from odoo_rich_cli.core import operations as ops
from odoo_rich_cli.core.operations import ModuleAction, ModuleState

app = typer.Typer(help="Install, upgrade, uninstall and inspect modules.", no_args_is_help=True)

ModulesArg = Annotated[
    list[str],
    typer.Argument(help="Technical names of the modules.", autocompletion=complete_module),
]
ModuleArg = Annotated[
    str, typer.Argument(help="Technical name of the module.", autocompletion=complete_module)
]


def _module_action(
    ctx: typer.Context,
    action: ModuleAction,
    label: str,
    modules: list[str],
    config: str | None,
    database: str | None,
) -> None:
    c = resolve(ctx, config, database)
    result = run_with_status(
        label, c, lambda: ops.module_action(c, action, modules), target=", ".join(modules)
    )
    finish(result)


@app.command()
def install(
    ctx: typer.Context, modules: ModulesArg, config: ConfigOpt = None, database: DatabaseOpt = None
) -> None:
    """Install modules. Already installed ones are skipped."""
    _module_action(ctx, "install", "Installing", modules, config, database)


@app.command()
def upgrade(
    ctx: typer.Context,
    modules: Annotated[
        list[str] | None,
        typer.Argument(help="Technical names of the modules.", autocompletion=complete_module),
    ] = None,
    outdated: Annotated[
        bool,
        typer.Option("--outdated", help="Upgrade every module whose version on disk is newer."),
    ] = False,
    config: ConfigOpt = None,
    database: DatabaseOpt = None,
) -> None:
    """Upgrade installed modules."""
    if bool(modules) == outdated:
        ui.exit_with_error("Give module names or --outdated (one of the two).")
    if modules:
        _module_action(ctx, "upgrade", "Upgrading", modules, config, database)
        return

    c = resolve(ctx, config, database)
    found = run_with_status("Checking versions", c, lambda: ops.module_outdated(c))
    exit_if_failed(found)
    names = [row["name"] for row in found.data or []]
    if not names:
        ui.show_success("Nothing to upgrade.")
        return
    result = run_with_status(
        "Upgrading", c, lambda: ops.module_action(c, "upgrade", names), target=", ".join(names)
    )
    finish(result)


@app.command()
def outdated(
    ctx: typer.Context,
    config: ConfigOpt = None,
    database: DatabaseOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """List installed modules whose version on disk is newer than in the database."""
    c = resolve(ctx, config, database)
    result = run_with_status("Checking versions", c, lambda: ops.module_outdated(c))
    exit_if_failed(result)
    rows = result.data or []
    if as_json:
        ui.print_json(rows)
        return
    ui.render_outdated(rows, result.message)


@app.command()
def uninstall(
    ctx: typer.Context, modules: ModulesArg, config: ConfigOpt = None, database: DatabaseOpt = None
) -> None:
    """Uninstall installed modules."""
    _module_action(ctx, "uninstall", "Uninstalling", modules, config, database)


@app.command()
def info(
    ctx: typer.Context,
    module: ModuleArg,
    config: ConfigOpt = None,
    database: DatabaseOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Show details about a module."""
    c = resolve(ctx, config, database)
    result = run_with_status("Fetching info", c, lambda: ops.module_info(c, module), target=module)
    exit_if_failed(result)
    if as_json:
        ui.print_json(result.data or {})
        return
    ui.render_module_info(result.data or {})


@app.command("list")
def list_modules(
    ctx: typer.Context,
    installed: Annotated[bool, typer.Option("--installed", help="Only installed modules.")] = False,
    uninstalled: Annotated[
        bool, typer.Option("--uninstalled", help="Only uninstalled modules.")
    ] = False,
    config: ConfigOpt = None,
    database: DatabaseOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """List modules, optionally filtered by state."""
    if installed and uninstalled:
        ui.exit_with_error("Use either --installed or --uninstalled, not both.")
    state: ModuleState = "installed" if installed else "uninstalled" if uninstalled else ""

    c = resolve(ctx, config, database)
    result = run_with_status("Listing modules", c, lambda: ops.module_list(c, state))
    exit_if_failed(result)
    if as_json:
        ui.print_json(result.data or [])
        return
    ui.render_module_list(result.data or [], result.message)


@app.command("update-list")
def update_list(ctx: typer.Context, config: ConfigOpt = None, database: DatabaseOpt = None) -> None:
    """Refresh the list of available modules from the addons paths."""
    c = resolve(ctx, config, database)
    finish(run_with_status("Updating module list", c, lambda: ops.update_list(c)))
