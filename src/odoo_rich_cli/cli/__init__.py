from typing import Annotated

import typer

from odoo_rich_cli import __version__, ui
from odoo_rich_cli.cli import assets, cron, db, dev, doctor, module, quality, user
from odoo_rich_cli.cli._common import ConfigOpt, DatabaseOpt, RootOptions
from odoo_rich_cli.core.project import ProjectError, find_project

app = typer.Typer(
    name="orc",
    help="A Rich-powered CLI for everyday Odoo development tasks.",
    no_args_is_help=False,
)

app.add_typer(module.app, name="module")
app.add_typer(db.app, name="db")
app.add_typer(cron.app, name="cron")
app.add_typer(user.app, name="user")
app.add_typer(assets.app, name="assets")
dev.register(app)
quality.register(app)
app.command("doctor")(doctor.doctor)


def _version(value: bool) -> None:
    if value:
        ui.console.print(f"orc {__version__}")
        raise typer.Exit()


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    config: ConfigOpt = None,
    database: DatabaseOpt = None,
    version: Annotated[
        bool,
        typer.Option(
            "--version", callback=_version, is_eager=True, help="Show the version and exit."
        ),
    ] = False,
) -> None:
    """Run without a command to open the interactive menu."""
    ctx.obj = RootOptions(config=config, database=database)
    if ctx.invoked_subcommand is not None:
        return

    try:
        find_project()
    except ProjectError as e:
        ui.exit_with_error(str(e))

    from odoo_rich_cli.menu import interactive_menu

    interactive_menu(config, database)
