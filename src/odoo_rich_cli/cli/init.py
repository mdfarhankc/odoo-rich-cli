from pathlib import Path
from typing import Annotated

import typer

from odoo_rich_cli import ui
from odoo_rich_cli.cli._common import exit_on_project_error
from odoo_rich_cli.cli.quality import (
    PYLINT_OCA_ONLY,
    PYLINT_ODOO_ARGS,
    PYLINT_ODOO_VERSION,
    RUFF_VERSION,
    detect_odoo_version,
    python_target,
)
from odoo_rich_cli.core.project import MIN_ODOO_VERSION, PROJECT_FILE, find_project
from odoo_rich_cli.core.setup import detect

app = typer.Typer()

PRE_COMMIT_TEMPLATE = """\
# Formatting only: ruff's lint fixes would sort and drop imports, and import order
# in an Odoo module's __init__.py can matter.
repos:
  - repo: https://github.com/astral-sh/ruff-pre-commit
    rev: v{ruff}
    hooks:
      - id: ruff-format
  - repo: https://github.com/OCA/pylint-odoo
    rev: v{pylint_odoo}
    hooks:
      - id: pylint_odoo
        args: [{pylint_args}, "--valid-odoo-versions={odoo}.0"]
"""

RUFF_TEMPLATE = """\
# Lowest Python version this Odoo series runs on, so formatting never produces newer syntax.
target-version = "{target}"
"""


@app.command()
def init(
    pre_commit: Annotated[
        Path | None,
        typer.Option(
            "--pre-commit",
            exists=True,
            file_okay=False,
            help="Also write ruff.toml and .pre-commit-config.yaml into this directory "
            "(the root of your custom addons repository).",
        ),
    ] = None,
    python: Annotated[
        Path | None,
        typer.Option("--python", help="Virtualenv (or python executable) to use for odoo-bin."),
    ] = None,
    show: Annotated[
        bool, typer.Option("--print", help="Show the detected .orc.toml without writing it.")
    ] = False,
) -> None:
    """Detect the project setup and write .orc.toml (never overwrites)."""
    root = Path.cwd()
    settings_file = root / PROJECT_FILE

    if settings_file.exists() and not show:
        ui.show_skipped(settings_file)
        if pre_commit is None:
            return
        with exit_on_project_error():
            version = detect_odoo_version(find_project())
    else:
        with exit_on_project_error(), ui.status("Detecting project setup", "", target=str(root)):
            detection = detect(root, python)
        for note in detection.notes:
            ui.show_note(note)
        if show:
            ui.show_success(detection.content.rstrip())
            return
        _write_new(settings_file, detection.content)
        version = detection.odoo_version

    if pre_commit is not None:
        _write_quality_config(pre_commit.resolve(), version)


def _write_quality_config(repo: Path, version: int | None) -> None:
    if version is None:
        ui.show_warning("Odoo version unknown; pre-commit config assumes the oldest supported.")
    pylint_args = ", ".join(f'"{arg}"' for arg in (*PYLINT_ODOO_ARGS, PYLINT_OCA_ONLY))
    _write_new(repo / "ruff.toml", RUFF_TEMPLATE.format(target=python_target(version)))
    _write_new(
        repo / ".pre-commit-config.yaml",
        PRE_COMMIT_TEMPLATE.format(
            ruff=RUFF_VERSION,
            pylint_odoo=PYLINT_ODOO_VERSION,
            pylint_args=pylint_args,
            odoo=version or MIN_ODOO_VERSION,
        ),
    )


def _write_new(path: Path, content: str) -> None:
    if path.exists():
        ui.show_skipped(path)
        return
    path.write_text(content, encoding="utf-8")
    ui.show_created(path)
