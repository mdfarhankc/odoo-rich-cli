from typing import Annotated

import typer

from odoo_rich_cli import ui
from odoo_rich_cli.cli._common import (
    ConfigOpt,
    DatabaseOpt,
    JsonOpt,
    data_or_exit,
    finish,
    resolve,
    run_with_status,
    show_data,
)
from odoo_rich_cli.cli._complete import complete_module
from odoo_rich_cli.core import operations as ops
from odoo_rich_cli.core.context import Context
from odoo_rich_cli.core.operations import ModuleAction, ModuleState

app = typer.Typer(help="Install, upgrade, uninstall and inspect modules.", no_args_is_help=True)

ModulesArg = Annotated[
    list[str],
    typer.Argument(help="Technical names of the modules.", autocompletion=complete_module),
]
ModuleArg = Annotated[
    str, typer.Argument(help="Technical name of the module.", autocompletion=complete_module)
]


_LABELS: dict[ModuleAction, str] = {
    "install": "Installing",
    "upgrade": "Upgrading",
    "uninstall": "Uninstalling",
}


def _apply(c: Context, action: ModuleAction, modules: list[str]) -> None:
    result = run_with_status(
        _LABELS[action], c, lambda: ops.module_action(c, action, modules), ", ".join(modules)
    )
    finish(result)


@app.command()
def install(
    ctx: typer.Context, modules: ModulesArg, config: ConfigOpt = None, database: DatabaseOpt = None
) -> None:
    """Install modules. Already installed ones are skipped."""
    _apply(resolve(ctx, config, database), "install", modules)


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
    c = resolve(ctx, config, database)
    if not modules:
        found = run_with_status("Checking versions", c, lambda: ops.module_outdated(c))
        modules = [row["name"] for row in data_or_exit(found)]
    if not modules:
        ui.show_success("Nothing to upgrade.")
        return
    _apply(c, "upgrade", modules)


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
    show_data(result, as_json, ui.render_outdated)


@app.command()
def uninstall(
    ctx: typer.Context, modules: ModulesArg, config: ConfigOpt = None, database: DatabaseOpt = None
) -> None:
    """Uninstall installed modules."""
    _apply(resolve(ctx, config, database), "uninstall", modules)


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
    show_data(result, as_json, ui.render_module_info)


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
    show_data(result, as_json, ui.render_module_list)


@app.command("update-list")
def update_list(ctx: typer.Context, config: ConfigOpt = None, database: DatabaseOpt = None) -> None:
    """Refresh the list of available modules from the addons paths."""
    c = resolve(ctx, config, database)
    finish(run_with_status("Updating module list", c, lambda: ops.update_list(c)))
