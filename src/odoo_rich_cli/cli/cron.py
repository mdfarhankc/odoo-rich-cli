from typing import Annotated

import typer

from odoo_rich_cli import ui
from odoo_rich_cli.cli._common import (
    ConfigOpt,
    DatabaseOpt,
    JsonOpt,
    finish,
    resolve,
    run_with_status,
    show_data,
)
from odoo_rich_cli.core import operations as ops

app = typer.Typer(help="List and switch scheduled actions.", no_args_is_help=True)


@app.command("list")
def list_crons(
    ctx: typer.Context,
    config: ConfigOpt = None,
    database: DatabaseOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """List all scheduled actions, active and inactive."""
    c = resolve(ctx, config, database)
    result = run_with_status("Listing crons", c, lambda: ops.cron_list(c))
    show_data(result, as_json, ui.render_cron_list)


@app.command()
def toggle(
    ctx: typer.Context,
    cron_id: Annotated[int, typer.Argument(help="Scheduled action ID (see 'orc cron list').")],
    config: ConfigOpt = None,
    database: DatabaseOpt = None,
) -> None:
    """Switch one scheduled action on or off."""
    c = resolve(ctx, config, database)
    finish(
        run_with_status(
            "Toggling cron", c, lambda: ops.cron_toggle(c, cron_id), target=f"#{cron_id}"
        )
    )


@app.command()
def off(ctx: typer.Context, config: ConfigOpt = None, database: DatabaseOpt = None) -> None:
    """Disable every active scheduled action (e.g. on a restored production copy)."""
    c = resolve(ctx, config, database)
    finish(run_with_status("Disabling all crons", c, lambda: ops.cron_off(c)))
