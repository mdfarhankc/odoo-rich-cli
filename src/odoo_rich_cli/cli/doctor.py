import typer

from odoo_rich_cli import ui
from odoo_rich_cli.cli._common import ConfigOpt, DatabaseOpt, JsonOpt, with_root_options
from odoo_rich_cli.core.diagnostics import diagnose

app = typer.Typer()

STATUS = {True: "ok", False: "fail", None: "warn"}


@app.command()
def doctor(
    ctx: typer.Context,
    config: ConfigOpt = None,
    database: DatabaseOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Check that orc can find and run this Odoo project."""
    checks = diagnose(*with_root_options(ctx, config, database))
    if as_json:
        ui.print_json(
            [{"check": c.name, "status": STATUS[c.passed], "detail": c.detail} for c in checks]
        )
    else:
        ui.render_checks(checks)
    if any(check.passed is False for check in checks):
        raise typer.Exit(1)
