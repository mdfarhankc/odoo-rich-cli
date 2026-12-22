from typing import Annotated

import typer

from odoo_rich_cli import __version__, ui
from odoo_rich_cli.cli import assets, cron, db, dev, doctor, i18n, module, quality, user
from odoo_rich_cli.cli._common import ConfigOpt, DatabaseOpt, RootOptions

# rich_markup_mode=None gives plain Click help and errors; sub-groups inherit it.
app = typer.Typer(
    name="orc",
    help="Everyday Odoo development tasks from the command line.",
    no_args_is_help=True,
    rich_markup_mode=None,
    pretty_exceptions_enable=False,
)

app.add_typer(module.app, name="module")
app.add_typer(db.app, name="db")
app.add_typer(cron.app, name="cron")
app.add_typer(user.app, name="user")
app.add_typer(assets.app, name="assets")
app.add_typer(i18n.app, name="i18n")
dev.register(app)
quality.register(app)
app.command("doctor")(doctor.doctor)


def _version(value: bool) -> None:
    if value:
        ui.console.print(f"orc {__version__}")
        raise typer.Exit()


@app.callback()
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
    ctx.obj = RootOptions(config=config, database=database)
