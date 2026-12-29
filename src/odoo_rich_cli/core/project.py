import importlib.util
import os
import re
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from odoo_rich_cli.core.settings import Settings

ODOO_BIN = "odoo-bin"
PROJECT_FILE = ".orc.toml"
MIN_ODOO_VERSION = 14

_VERSION_RE = re.compile(r"^version_info\s*=\s*\(\s*(\d+)", re.MULTILINE)
_VENV_PYTHONS = ("Scripts/python.exe", "bin/python")

# Prints the version of a Python that can run Odoo. Runs on Python 3.6 and later.
PYTHON_PROBE = "import sys, psycopg2; print('%d.%d' % sys.version_info[:2])"


class ProjectError(Exception):
    pass


def _default_settings() -> "Settings":
    from odoo_rich_cli.core.settings import Settings

    return Settings()


@dataclass(frozen=True)
class Project:
    root: Path
    odoo_bin: Path | None
    settings: "Settings" = field(default_factory=_default_settings)
    settings_file: Path | None = None

    @property
    def odoo_dir(self) -> Path | None:
        return self.odoo_bin.parent if self.odoo_bin else None

    @property
    def is_docker(self) -> bool:
        return self.settings.docker is not None


@dataclass(frozen=True)
class Interpreter:
    path: Path
    source: str


def find_project(start: Path | None = None) -> Project:
    base = (start or Path.cwd()).resolve()
    settings_file = _find_upward(base, PROJECT_FILE)

    if settings_file is None:
        bin_path = base / ODOO_BIN
        if not bin_path.is_file():
            raise ProjectError(
                f"Not an Odoo project: no '{ODOO_BIN}' or '{PROJECT_FILE}' found in {base}. "
                f"Run orc from the root of an Odoo project, or create a {PROJECT_FILE}."
            )
        return Project(root=base, odoo_bin=bin_path)

    root = settings_file.parent
    settings = load_settings(settings_file)
    configured_bin = settings.odoo_bin or root / ODOO_BIN
    local_bin: Path | None = configured_bin
    if not configured_bin.is_file():
        if settings.docker is None:
            raise ProjectError(f"odoo-bin not found at {configured_bin} (from {settings_file}).")
        local_bin = None  # Docker projects do not need a local checkout.
    return Project(root=root, odoo_bin=local_bin, settings=settings, settings_file=settings_file)


def load_settings(path: Path) -> "Settings":
    from pydantic import ValidationError

    from odoo_rich_cli.core.settings import Settings, describe_errors

    try:
        with path.open("rb") as f:
            data = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise ProjectError(f"Invalid TOML in {path}: {e}") from e
    try:
        return Settings.model_validate(data, context={"base": path.parent})
    except ValidationError as e:
        raise ProjectError(f"Invalid settings in {path}:\n{describe_errors(e)}") from e


def custom_module(project: Project, name: str) -> Path | None:
    """A module from custom_addons, whose entries are module folders or folders of modules."""
    for entry in project.settings.custom_addons:
        for folder in (entry / name, entry):
            if folder.name == name and (folder / "__manifest__.py").is_file():
                return folder
    return None


def odoo_version(project: Project) -> int | None:
    """Major version from the local checkout; None for Docker projects or when unreadable."""
    if project.odoo_dir is None:
        return None
    release = project.odoo_dir / "odoo" / "release.py"
    try:
        match = _VERSION_RE.search(release.read_text(encoding="utf-8"))
    except OSError:
        return None
    return int(match.group(1)) if match else None


def min_python(odoo: int | None) -> tuple[int, int]:
    """Oldest Python the Odoo series supports (python_requires in its setup.py)."""
    if odoo is None or odoo <= 14:
        return (3, 6)
    return (3, 7) if odoo <= 16 else (3, 10)


def resolve_interpreter(project: Project) -> Interpreter:
    configured = project.settings.python
    if configured is not None:
        python = python_in(configured)
        if python is None:
            raise ProjectError(f"Python from {PROJECT_FILE} not found: {configured}")
        return Interpreter(python, PROJECT_FILE)

    venv = os.environ.get("VIRTUAL_ENV")
    if venv:
        python = python_in(Path(venv))
        if python is not None:
            return Interpreter(python, "$VIRTUAL_ENV")

    for name in (".venv", "venv"):
        python = python_in(project.root / name)
        if python is not None:
            return Interpreter(python, f"./{name}")

    # orc's own Python only works when orc is installed inside the Odoo venv.
    if importlib.util.find_spec("psycopg2") is not None:
        return Interpreter(Path(sys.executable), "orc's own Python")

    raise ProjectError(
        "Cannot find the Python environment for this Odoo project. Activate its virtualenv, "
        f"create ./.venv, or set 'python' in {PROJECT_FILE}. Run 'orc doctor' for details."
    )


def python_in(path: Path) -> Path | None:
    """The interpreter of a virtualenv folder, or `path` itself when it is an executable."""
    if path.is_file():
        return path
    for rel in _VENV_PYTHONS:
        candidate = path / rel
        if candidate.is_file():
            return candidate
    return None


def _find_upward(start: Path, name: str) -> Path | None:
    for directory in (start, *start.parents):
        candidate = directory / name
        if candidate.is_file():
            return candidate
    return None
