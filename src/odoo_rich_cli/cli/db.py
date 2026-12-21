from datetime import datetime
from pathlib import Path
from typing import Annotated

import typer

from odoo_rich_cli import ui
from odoo_rich_cli.cli._common import (
    ConfigOpt,
    DatabaseOpt,
    exit_if_failed,
    finish,
    require_db_management,
    resolve,
    run_with_status,
)
from odoo_rich_cli.core import operations as ops

app = typer.Typer(
    help="List, back up, restore, duplicate and drop databases.", no_args_is_help=True
)


def default_backup_path(name: str) -> Path:
    return Path(f"{name}-{datetime.now():%Y%m%d-%H%M%S}.zip").resolve()


@app.command("list")
def list_databases(
    ctx: typer.Context, config: ConfigOpt = None, database: DatabaseOpt = None
) -> None:
    """List databases on the configured PostgreSQL server."""
    c = resolve(ctx, config, database, need_db=False)
    result = run_with_status("Listing databases", c, lambda: ops.db_list(c))
    exit_if_failed(result)
    ui.render_db_list(result.data or [], result.message)


@app.command()
def backup(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(help="Database to back up.")],
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Output zip (default: ./<name>-<timestamp>.zip)."),
    ] = None,
    config: ConfigOpt = None,
    database: DatabaseOpt = None,
) -> None:
    """Back up a database (with filestore) to a zip file."""
    c = resolve(ctx, config, database, need_db=False)
    require_db_management(c)
    target = output.resolve() if output else default_backup_path(name)
    if not target.parent.is_dir():
        ui.exit_with_error(f"Output directory does not exist: {target.parent}")

    result = run_with_status(
        "Backing up", c, lambda: ops.db_backup(c, name, str(target)), target=name
    )
    finish(result)


@app.command()
def restore(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(help="Name of the database to create.")],
    file: Annotated[Path, typer.Argument(help="Backup zip to restore.")],
    copy: Annotated[
        bool, typer.Option("--copy", help="Restore as a copy (new database UUID).")
    ] = False,
    config: ConfigOpt = None,
    database: DatabaseOpt = None,
) -> None:
    """Restore a database from a backup zip."""
    if not file.is_file():
        ui.exit_with_error(f"Backup file not found: {file}")
    c = resolve(ctx, config, database, need_db=False)
    require_db_management(c)

    source = str(file.resolve())
    result = run_with_status(
        "Restoring", c, lambda: ops.db_restore(c, name, source, copy=copy), target=name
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
    require_db_management(c)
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
    require_db_management(c)
    if name == c.database:
        ui.exit_with_error(
            f"Refusing to drop '{name}': it is the database orc connects to. "
            "Pass -d with another database."
        )
    if not yes and not typer.confirm(f"Drop database '{name}'? This cannot be undone."):
        raise typer.Exit()

    finish(run_with_status("Dropping", c, lambda: ops.db_drop(c, name), target=name))
