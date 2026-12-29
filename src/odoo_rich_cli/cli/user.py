from typing import Annotated

import typer

from odoo_rich_cli.cli._common import ConfigOpt, DatabaseOpt, finish, resolve, run_with_status
from odoo_rich_cli.core import operations as ops

app = typer.Typer(help="Manage users.", no_args_is_help=True)


@app.command("reset-password")
def reset_password(
    ctx: typer.Context,
    password: Annotated[
        str,
        typer.Option(
            "--password",
            "-p",
            prompt="New password",
            hide_input=True,
            confirmation_prompt=True,
            help="New password. Prompted (hidden) when omitted.",
        ),
    ],
    login: Annotated[str, typer.Option("--user", "-u", help="User login.")] = "admin",
    config: ConfigOpt = None,
    database: DatabaseOpt = None,
) -> None:
    """Reset a user's password."""
    c = resolve(ctx, config, database)
    finish(
        run_with_status(
            "Resetting password for",
            c,
            lambda: ops.reset_password(c, login, password),
            target=login,
        )
    )
