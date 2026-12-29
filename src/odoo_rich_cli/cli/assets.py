import typer

from odoo_rich_cli.cli._common import ConfigOpt, DatabaseOpt, finish, resolve, run_with_status
from odoo_rich_cli.core import operations as ops

app = typer.Typer(help="Manage compiled web assets.", no_args_is_help=True)


@app.command()
def clear(ctx: typer.Context, config: ConfigOpt = None, database: DatabaseOpt = None) -> None:
    """Delete compiled CSS/JS bundles so Odoo rebuilds them on the next page load."""
    c = resolve(ctx, config, database)
    finish(run_with_status("Clearing assets", c, lambda: ops.assets_clear(c)))
