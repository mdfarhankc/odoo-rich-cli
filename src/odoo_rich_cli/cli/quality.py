import shutil
import subprocess
from pathlib import Path
from typing import Annotated

import typer
from rich.text import Text

from odoo_rich_cli import ui
from odoo_rich_cli.cli._complete import complete_module
from odoo_rich_cli.core.backend import project_odoo_version
from odoo_rich_cli.core.project import (
    MIN_ODOO_VERSION,
    PROJECT_FILE,
    Project,
    ProjectError,
    find_project,
)
from odoo_rich_cli.core.setup import detect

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


def python_target(version: int | None) -> str:
    """Lowest Python of the Odoo series: 14.0 is 3.6 (ruff's minimum is py37), 15-16 are 3.7, 17+ 3.10."""
    if version is not None and version >= 17:
        return "py310"
    return "py37"


def fmt(
    targets: TargetsArg = None,
    check: Annotated[
        bool, typer.Option("--check", help="Only report files that would change.")
    ] = False,
) -> None:
    """Format Python code with ruff.

    Formatting only: imports are never sorted or removed.
    """
    project = _project()
    target = python_target(_odoo_version(project))
    failed = False
    for path in _targets(project, targets or []):
        # --no-cache: ruff would otherwise leave a .ruff_cache folder in the project.
        args = ["format", "--no-cache", *(["--check"] if check else [])]
        if not _has_ruff_config(path):
            args += ["--target-version", target]
        failed |= _uvx([f"ruff@{RUFF_VERSION}", *args, str(path)], project.root) != 0
    if failed:
        raise typer.Exit(1)


def lint(targets: TargetsArg = None) -> None:
    """Check modules with pylint-odoo (Odoo-specific checks only)."""
    project = _project()
    version = _odoo_version(project) or MIN_ODOO_VERSION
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
    files: dict[Path, str] = {}
    version: int | None = None

    if show or not settings_file.exists():
        try:
            with ui.status("Detecting project setup", "", target=str(root)):
                detection = detect(root, python)
        except ProjectError as e:
            ui.exit_with_error(str(e))
        for note in detection.notes:
            ui.err_console.print(Text(note, style="dim"))
        if show:
            ui.console.print(Text(detection.content.rstrip()))
            return
        files[settings_file] = detection.content
        version = detection.odoo_version
    else:
        ui.console.print(Text.assemble(("Skipped ", "yellow"), f"{settings_file} (already exists)"))
        version = _odoo_version(_project()) if pre_commit else None

    if pre_commit is not None:
        repo = pre_commit.resolve()
        if version is None:
            ui.show_warning("Odoo version unknown; pre-commit config assumes the oldest supported.")
        series = version or MIN_ODOO_VERSION
        pylint_args = ", ".join(f'"{a}"' for a in (*PYLINT_ODOO_ARGS, PYLINT_OCA_ONLY))
        files[repo / "ruff.toml"] = RUFF_TEMPLATE.format(target=python_target(series))
        files[repo / ".pre-commit-config.yaml"] = PRE_COMMIT_TEMPLATE.format(
            ruff=RUFF_VERSION,
            pylint_odoo=PYLINT_ODOO_VERSION,
            pylint_args=pylint_args,
            odoo=series,
        )

    for path, content in files.items():
        if path.exists():
            ui.console.print(Text.assemble(("Skipped ", "yellow"), f"{path} (already exists)"))
            continue
        path.write_text(content, encoding="utf-8")
        ui.console.print(Text.assemble(("Created ", "green"), str(path)))


def register(app: typer.Typer) -> None:
    app.command("fmt")(fmt)
    app.command("lint")(lint)
    app.command("init")(init)


def _project() -> Project:
    try:
        return find_project()
    except ProjectError as e:
        ui.exit_with_error(str(e))


def _odoo_version(project: Project) -> int | None:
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
    for addons in project.settings.custom_addons:
        if (addons / item / "__manifest__.py").is_file():
            return addons / item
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
    try:
        return subprocess.run([uvx, *args], cwd=cwd).returncode
    except KeyboardInterrupt:
        return 130
