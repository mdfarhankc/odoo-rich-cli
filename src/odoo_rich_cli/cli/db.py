from datetime import datetime
from pathlib import Path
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
from odoo_rich_cli.core import operations as ops
from odoo_rich_cli.core.project import ProjectError
from odoo_rich_cli.core.runner import run_captured, tail

app = typer.Typer(
    help="List, back up, restore, duplicate, neutralize and drop databases.", no_args_is_help=True
)


def default_backup_path(name: str, suffix: str = ".zip") -> Path:
    return Path(f"{name}-{datetime.now():%Y%m%d-%H%M%S}{suffix}").resolve()


@app.command("list")
def list_databases(
    ctx: typer.Context,
    config: ConfigOpt = None,
    database: DatabaseOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """List databases on the configured PostgreSQL server."""
    c = resolve(ctx, config, database, need_db=False)
    result = run_with_status("Listing databases", c, lambda: ops.db_list(c))
    exit_if_failed(result)
    if as_json:
        ui.print_json(result.data or [])
        return
    ui.render_db_list(result.data or [], result.message)


@app.command()
def backup(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(help="Database to back up.")],
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Output file (default: ./<name>-<timestamp>.zip)."),
    ] = None,
    no_filestore: Annotated[
        bool,
        typer.Option(
            "--no-filestore",
            help="Database only, as a PostgreSQL .dump (no attachments; smaller and faster).",
        ),
    ] = False,
    config: ConfigOpt = None,
    database: DatabaseOpt = None,
) -> None:
    """Back up a database with its filestore to a zip file."""
    c = resolve(ctx, config, database, need_db=False)
    suffix = ".dump" if no_filestore else ".zip"
    target = output.resolve() if output else default_backup_path(name, suffix)
    if not target.parent.is_dir():
        ui.exit_with_error(f"Output directory does not exist: {target.parent}")

    result = run_with_status(
        "Backing up",
        c,
        lambda: ops.db_backup(c, name, target, filestore=not no_filestore),
        target=name,
    )
    finish(result)


@app.command()
def restore(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(help="Name of the database to create.")],
    file: Annotated[
        Path, typer.Argument(exists=True, dir_okay=False, help="Backup to restore (.zip or .dump).")
    ],
    copy: Annotated[
        bool, typer.Option("--copy", help="Restore as a copy (new database UUID).")
    ] = False,
    safe: Annotated[
        bool,
        typer.Option(
            "--safe",
            help="Restore as a copy and neutralize it: no outgoing mail, crons or payments.",
        ),
    ] = False,
    config: ConfigOpt = None,
    database: DatabaseOpt = None,
) -> None:
    """Restore a database from a backup (.zip with filestore, or .dump)."""
    c = resolve(ctx, config, database, need_db=False)

    source = file.resolve()
    result = run_with_status(
        "Restoring",
        c,
        lambda: ops.db_restore(c, name, source, copy=copy or safe, neutralize=safe),
        target=name,
    )
    finish(result)


@app.command()
def duplicate(
    ctx: typer.Context,
    source: Annotated[str, typer.Argument(help="Database to copy.")],
    target: Annotated[str, typer.Argument(help="Name of the new database.")],
    config: ConfigOpt = None,
    database: DatabaseOpt = None,
) -> None:
    """Duplicate a database (with filestore)."""
    c = resolve(ctx, config, database, need_db=False)
    result = run_with_status(
        "Duplicating",
        c,
        lambda: ops.db_duplicate(c, source, target),
        target=f"{source} -> {target}",
    )
    finish(result)


@app.command()
def drop(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(help="Database to drop.")],
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Skip the confirmation.")] = False,
    config: ConfigOpt = None,
    database: DatabaseOpt = None,
) -> None:
    """Drop a database and its filestore. Asks for confirmation unless --yes is given."""
    c = resolve(ctx, config, database, need_db=False)
    if name == c.database:
        ui.exit_with_error(
            f"Refusing to drop '{name}': it is the database orc connects to. "
            "Pass -d with another database."
        )
    if not yes and not typer.confirm(f"Drop database '{name}'? This cannot be undone."):
        raise typer.Exit()

    finish(run_with_status("Dropping", c, lambda: ops.db_drop(c, name), target=name))


NEUTRALIZE_SINCE = 16


@app.command()
def neutralize(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(help="Database to neutralize (e.g. a restored copy).")],
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Skip the confirmation.")] = False,
    config: ConfigOpt = None,
    database: DatabaseOpt = None,
) -> None:
    """Make a production copy safe: no outgoing mail, crons or payments (Odoo 16+)."""
    c = resolve(ctx, config, database, need_db=False)
    version = c.backend.odoo_version()
    if version is None:
        ui.exit_with_error("Cannot detect the Odoo version; run 'orc doctor'.")
    if version < NEUTRALIZE_SINCE:
        ui.exit_with_error(
            f"odoo-bin neutralize exists from Odoo {NEUTRALIZE_SINCE}.0; this project is "
            f"{version}.0. On a restored copy, use 'orc cron off' and disable outgoing mail "
            "servers instead."
        )
    if not yes and not typer.confirm(
        f"Neutralize '{name}'? Outgoing mail, crons and payment providers will be disabled."
    ):
        raise typer.Exit()

    try:
        with ui.status("Neutralizing", name):
            code, output = run_captured(c, ["neutralize", *c.backend.config_args(), "-d", name])
    except ProjectError as e:
        ui.exit_with_error(str(e))
    if code != 0:
        ui.exit_with_error(f"odoo-bin neutralize exited with code {code}:\n{tail(output)}")
    ui.show_success(f"Database '{name}' neutralized.")
