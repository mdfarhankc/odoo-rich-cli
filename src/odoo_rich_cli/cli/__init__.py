import sys
from typing import Annotated

import typer

from odoo_rich_cli import __version__, ui
from odoo_rich_cli.cli import assets, cron, db, dev, doctor, i18n, init, module, quality, user
from odoo_rich_cli.cli._common import ConfigOpt, DatabaseOpt, RootOptions
from odoo_rich_cli.cli._complete import complete_project_command
from odoo_rich_cli.core.project import ProjectError, find_project
from odoo_rich_cli.core.project_commands import expand, find_call, mistyped_call

# rich_markup_mode=None gives plain Click help and errors; sub-groups inherit it.
app = typer.Typer(
    name="orc",
    help="Everyday Odoo development tasks from the command line.",
    no_args_is_help=True,
    rich_markup_mode=None,
    pretty_exceptions_enable=False,
)

# Without a name, the commands are added at the top level.
for commands in (dev, quality, init, doctor):
    app.add_typer(commands.app)
app.add_typer(module.app, name="module")
app.add_typer(db.app, name="db")
app.add_typer(cron.app, name="cron")
app.add_typer(user.app, name="user")
app.add_typer(assets.app, name="assets")
app.add_typer(i18n.app, name="i18n")


def _version(value: bool) -> None:
    if value:
        ui.console.print(f"orc {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    ctx: typer.Context,
    config: ConfigOpt = None,
    database: DatabaseOpt = None,
    command: Annotated[
        str | None,
        typer.Option(
            "--command",
            "-C",
            metavar="NAME",
            autocompletion=complete_project_command,
            help="Run a project command from [commands] in .orc.toml.",
        ),
    ] = None,
    version: Annotated[
        bool,
        typer.Option(
            "--version", callback=_version, is_eager=True, help="Show the version and exit."
        ),
    ] = False,
) -> None:
    ctx.obj = RootOptions(config=config, database=database)


def entrypoint() -> None:
    """The `orc` command: expands -C NAME from .orc.toml, then runs the app."""
    try:
        args = _expand_project_command(sys.argv[1:])
    except ProjectError as e:
        ui.show_failure(str(e))
        sys.exit(1)
    # Through sys.argv, not app(args): Typer expands wildcards on Windows only for sys.argv.
    sys.argv[1:] = args
    app(prog_name="orc")


def _expand_project_command(args: list[str]) -> list[str]:
    if find_call(args):
        args = expand(args, find_project().settings.commands)
        ui.show_note(f"orc {' '.join(args)}")
    elif name := _mistyped_command(args):
        raise ProjectError(
            f"-c is the config file, and there is no file '{name}'. Did you mean: orc -C {name}"
        )
    return args


def _mistyped_command(args: list[str]) -> str | None:
    try:
        return mistyped_call(args, find_project().settings.commands)
    except ProjectError:
        return None  # The command itself reports project problems.
