import shutil
from pathlib import Path
from typing import Annotated

import typer

from odoo_rich_cli import ui
from odoo_rich_cli.cli._common import exit_on_project_error
from odoo_rich_cli.cli._complete import complete_module
from odoo_rich_cli.core.backend import project_odoo_version
from odoo_rich_cli.core.process import attach
from odoo_rich_cli.core.project import (
    MIN_ODOO_VERSION,
    PROJECT_FILE,
    Project,
    custom_module,
    find_project,
    min_python,
)

app = typer.Typer()

RUFF_VERSION = "0.17.8"
PYLINT_ODOO_VERSION = "10.1.0"
RUFF_CONFIG_FILES = ("ruff.toml", ".ruff.toml")
PYLINT_ODOO_ARGS = ("--load-plugins=pylint_odoo", "--disable=all", "--enable=odoolint")
# OCA house rules (author must be the OCA, README.rst required), not general Odoo problems.
PYLINT_OCA_ONLY = "--disable=manifest-required-author,missing-readme"

TargetsArg = Annotated[
    list[str] | None,
    typer.Argument(
        help=f"Module names or paths (default: custom_addons from {PROJECT_FILE}).",
        autocompletion=complete_module,
    ),
]


def python_target(odoo: int | None) -> str:
    """ruff's name for the oldest Python of the Odoo series; ruff itself starts at 3.7."""
    major, minor = max(min_python(odoo), (3, 7))
    return f"py{major}{minor}"


@app.command()
def fmt(
    targets: TargetsArg = None,
    check: Annotated[
        bool, typer.Option("--check", help="Only report files that would change.")
    ] = False,
) -> None:
    """Format Python code with ruff.

    Formatting only: imports are never sorted or removed.
    """
    with exit_on_project_error():
        project = find_project()
    target = python_target(detect_odoo_version(project))
    failed = False
    for path in _targets(project, targets or []):
        # --no-cache: ruff would otherwise leave a .ruff_cache folder in the project.
        args = ["format", "--no-cache", *(["--check"] if check else [])]
        if not _has_ruff_config(path):
            args += ["--target-version", target]
        failed |= _uvx([f"ruff@{RUFF_VERSION}", *args, str(path)], project.root) != 0
    if failed:
        raise typer.Exit(1)


@app.command()
def lint(targets: TargetsArg = None) -> None:
    """Check modules with pylint-odoo (Odoo-specific checks only)."""
    with exit_on_project_error():
        project = find_project()
    version = detect_odoo_version(project) or MIN_ODOO_VERSION
    paths = [str(p) for p in _targets(project, targets or [])]
    args = [
        "--with",
        f"pylint-odoo=={PYLINT_ODOO_VERSION}",
        "pylint",
        *PYLINT_ODOO_ARGS,
        PYLINT_OCA_ONLY,
        f"--valid-odoo-versions={version}.0",
        *paths,
    ]
    if _uvx(args, project.root) != 0:
        raise typer.Exit(1)
    ui.show_success("No issues found.")


def detect_odoo_version(project: Project) -> int | None:
    version = project_odoo_version(project)
    if version is None:
        ui.show_warning("Could not detect the Odoo version; assuming the oldest supported.")
    return version


def _targets(project: Project, items: list[str]) -> list[Path]:
    if not items:
        if not project.settings.custom_addons:
            ui.exit_with_error(
                f"No modules or paths given, and no 'custom_addons' in {PROJECT_FILE}. "
                "orc does not guess, so Odoo core and Enterprise code are never touched."
            )
        missing = [str(p) for p in project.settings.custom_addons if not p.is_dir()]
        if missing:
            ui.exit_with_error(f"custom_addons path(s) not found: {', '.join(missing)}")
        return list(project.settings.custom_addons)

    return [_target(project, item) for item in items]


def _target(project: Project, item: str) -> Path:
    path = Path(item)
    if path.exists():
        return path.resolve()
    if module := custom_module(project, item):
        return module
    ui.exit_with_error(f"'{item}' is not a path or a module in custom_addons.")


def _has_ruff_config(path: Path) -> bool:
    start = path if path.is_dir() else path.parent
    for directory in (start, *start.parents):
        if any((directory / name).is_file() for name in RUFF_CONFIG_FILES):
            return True
        pyproject = directory / "pyproject.toml"
        if pyproject.is_file() and "[tool.ruff" in pyproject.read_text(
            encoding="utf-8", errors="replace"
        ):
            return True
    return False


def _uvx(args: list[str], cwd: Path) -> int:
    uvx = shutil.which("uvx")
    if uvx is None:
        ui.exit_with_error("uvx not found. Install uv: https://docs.astral.sh/uv/")
    return attach([uvx, *args], cwd)
