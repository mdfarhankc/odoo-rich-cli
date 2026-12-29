from pathlib import Path
from typing import Annotated, Any

import typer

from odoo_rich_cli import ui
from odoo_rich_cli.cli._common import (
    ConfigOpt,
    DatabaseOpt,
    exit_if_failed,
    resolve,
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
from odoo_rich_cli.core.project import ProjectError
from odoo_rich_cli.core.runner import run_captured, tail

app = typer.Typer(help="Export, import and install translations.", no_args_is_help=True)

IMPORT_SUFFIXES = (".po", ".csv")


def _version(c: Context) -> int:
    version = c.backend.odoo_version()
    if version is None:
        ui.exit_with_error("Cannot detect the Odoo version; run 'orc doctor'.")
    return version


def _check(
    c: Context, modules: list[str], langs: list[str], *, require_active: bool
) -> dict[str, Any]:
    result = run_with_status(
        "Checking", c, lambda: ops.i18n_check(c, modules, langs, require_active=require_active)
    )
    exit_if_failed(result)
    data: dict[str, Any] = result.data or {}
    return data


def _run(c: Context, label: str, args: list[str], target: str) -> None:
    try:
        with ui.status(label, c.database, target=target):
            code, output = run_captured(c, args)
    except ProjectError as e:
        ui.exit_with_error(str(e))
    if code != 0:
        ui.exit_with_error(f"odoo-bin exited with code {code}:\n{tail(output)}")


def _module_dir(c: Context, module: str, odoo_path: str | None) -> Path | None:
    """The module folder on the host: custom_addons first, then Odoo's own path (local only)."""
    for addons in c.project.settings.custom_addons:
        if (addons / module / "__manifest__.py").is_file():
            return addons / module
    if not c.is_docker and odoo_path:
        return Path(odoo_path)
    return None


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
    version = _version(c)
    data = _check(c, modules, [lang] if lang else [], require_active=True)
    lang_info = data["langs"][0] if lang else None
    code = lang_info["code"] if lang_info else None
    iso = lang_info["iso_code"] if lang_info else None

    for module in modules:
        if output is not None:
            dest = output.resolve()
        else:
            folder = _module_dir(c, module, data["modules"].get(module))
            if folder is None:
                ui.exit_with_error(
                    f"Cannot find {module} on this machine; list its folder in custom_addons "
                    "in .orc.toml, or pass --output."
                )
            dest = folder / "i18n" / export_filename(module, iso)

        temp = c.backend.temp_path(export_suffix(version, code))
        args = export_args(version, c.backend.config_args(), c.database, module, code, temp)
        try:
            _run(c, "Exporting", args, module)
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
    exit_if_failed(result)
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
    version = _version(c)
    codes = [lang["code"] for lang in _check(c, [], langs, require_active=False)["langs"]]
    _run(
        c,
        "Installing",
        loadlang_args(version, c.backend.config_args(), c.database, codes),
        " ".join(codes),
    )
    ui.show_success(f"Installed {', '.join(codes)}.")
