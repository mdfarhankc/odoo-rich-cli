from pathlib import Path
from typing import Annotated, Any

import typer

from odoo_rich_cli import ui
from odoo_rich_cli.cli._common import (
    ConfigOpt,
    DatabaseOpt,
    data_or_exit,
    require_odoo_version,
    resolve,
    run_odoo_with_status,
    run_with_status,
)
from odoo_rich_cli.cli._complete import complete_module
from odoo_rich_cli.core import operations as ops
from odoo_rich_cli.core.context import Context
from odoo_rich_cli.core.i18n import (
    export_args,
    export_filename,
    export_suffix,
    loadlang_args,
)
from odoo_rich_cli.core.project import ProjectError, custom_module

app = typer.Typer(help="Export, import and install translations.", no_args_is_help=True)

IMPORT_SUFFIXES = (".po", ".csv")


def _check(
    c: Context, modules: list[str], langs: list[str], *, require_active: bool
) -> dict[str, Any]:
    """Paths of the modules and codes of the languages, once Odoo confirms they exist."""
    result = run_with_status(
        "Checking", c, lambda: ops.i18n_check(c, modules, langs, require_active=require_active)
    )
    data: dict[str, Any] = data_or_exit(result)
    return data


def _default_path(c: Context, module: str, odoo_path: str | None, iso_code: str | None) -> Path:
    """<module>/i18n/<file>, in custom_addons or, for local projects, where Odoo found it."""
    filename = export_filename(module, iso_code)
    if folder := custom_module(c.project, module):
        return folder / "i18n" / filename
    if odoo_path and not c.project.is_docker:
        return Path(odoo_path) / "i18n" / filename
    ui.exit_with_error(
        f"Cannot find {module} on this machine; list its folder in custom_addons "
        "in .orc.toml, or pass --output."
    )


@app.command()
def export(
    ctx: typer.Context,
    modules: Annotated[
        list[str],
        typer.Argument(help="Installed modules to export.", autocompletion=complete_module),
    ],
    lang: Annotated[
        str | None,
        typer.Option(
            "--lang", "-l", help="Language code (e.g. ar_001). Omit for the .pot template."
        ),
    ] = None,
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Write to this file (one module only)."),
    ] = None,
    config: ConfigOpt = None,
    database: DatabaseOpt = None,
) -> None:
    """Export translations to <module>/i18n/<lang>.po, or <module>.pot without --lang.

    Existing files are replaced, as Odoo does.
    """
    if output is not None and len(modules) > 1:
        ui.exit_with_error("--output works with a single module.")
    c = resolve(ctx, config, database)
    version = require_odoo_version(c)
    data = _check(c, modules, [lang] if lang else [], require_active=True)
    lang_info = data["langs"][0] if lang else None
    code = lang_info["code"] if lang_info else None
    iso = lang_info["iso_code"] if lang_info else None

    for module in modules:
        dest = output or _default_path(c, module, data["modules"][module], iso)
        dest = dest.resolve()
        temp = c.backend.temp_path(export_suffix(version, code))
        args = export_args(version, c.backend.config_args(), c.database, module, code, temp)
        try:
            run_odoo_with_status("Exporting", c, args, target=module)
            dest.parent.mkdir(parents=True, exist_ok=True)
            existed = dest.exists()
            c.backend.copy_out(temp, dest)
        except (OSError, ProjectError) as e:
            ui.exit_with_error(f"Exported {module} but could not save {dest}: {e}")
        finally:
            c.backend.remove(temp)
        ui.show_success(f"{'Updated' if existed else 'Created'} {dest}")


@app.command("import")
def import_file(
    ctx: typer.Context,
    file: Annotated[
        Path, typer.Argument(exists=True, dir_okay=False, help="A .po or .csv translation file.")
    ],
    lang: Annotated[str, typer.Option("--lang", "-l", help="Language code (e.g. ar_001).")],
    overwrite: Annotated[
        bool, typer.Option("--overwrite", help="Replace existing translations.")
    ] = False,
    config: ConfigOpt = None,
    database: DatabaseOpt = None,
) -> None:
    """Import a translation file into the database."""
    if file.suffix.lower() not in IMPORT_SUFFIXES:
        ui.exit_with_error(f"Use a {' or '.join(IMPORT_SUFFIXES)} file.")
    c = resolve(ctx, config, database)
    code = _check(c, [], [lang], require_active=True)["langs"][0]["code"]
    file_format = file.suffix.lower().lstrip(".")
    result = run_with_status(
        "Importing",
        c,
        lambda: ops.i18n_import(c, file.read_bytes(), file_format, code, overwrite=overwrite),
        target=file.name,
    )
    data_or_exit(result)
    ui.show_success(f"Imported {file.name} for {code}.")


@app.command()
def loadlang(
    ctx: typer.Context,
    langs: Annotated[list[str], typer.Argument(help="Language codes (e.g. ar_001 fr_FR).")],
    config: ConfigOpt = None,
    database: DatabaseOpt = None,
) -> None:
    """Install languages and load their translations."""
    c = resolve(ctx, config, database)
    version = require_odoo_version(c)
    codes = [lang["code"] for lang in _check(c, [], langs, require_active=False)["langs"]]
    args = loadlang_args(version, c.backend.config_args(), c.database, codes)
    run_odoo_with_status("Installing", c, args, target=" ".join(codes))
    ui.show_success(f"Installed {', '.join(codes)}.")
