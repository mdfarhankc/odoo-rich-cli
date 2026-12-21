import importlib.util
import os
import re
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ODOO_BIN = "odoo-bin"
PROJECT_FILE = ".orc.toml"
MIN_ODOO_VERSION = 14

_VERSION_RE = re.compile(r"^version_info\s*=\s*\(\s*(\d+)", re.MULTILINE)
_VENV_PYTHONS = ("Scripts/python.exe", "bin/python")
_STR_KEYS = ("config", "database", "odoo_bin", "python")


class ProjectError(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    """Values from .orc.toml, with paths resolved against the file's directory."""

    config: Path | None = None
    database: str | None = None
    odoo_bin: Path | None = None
    python: Path | None = None
    custom_addons: tuple[Path, ...] = ()


@dataclass(frozen=True)
class Project:
    root: Path
    odoo_bin: Path
    settings: Settings = field(default_factory=Settings)
    settings_file: Path | None = None

    @property
    def odoo_dir(self) -> Path:
        return self.odoo_bin.parent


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
    bin_path = settings.odoo_bin or root / ODOO_BIN
    if not bin_path.is_file():
        raise ProjectError(f"odoo-bin not found at {bin_path} (from {settings_file}).")
    return Project(root=root, odoo_bin=bin_path, settings=settings, settings_file=settings_file)


def load_settings(path: Path) -> Settings:
    try:
        with path.open("rb") as f:
            data = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise ProjectError(f"Invalid TOML in {path}: {e}") from e

    allowed = {*_STR_KEYS, "custom_addons"}
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise ProjectError(
            f"Unknown key(s) in {path}: {', '.join(unknown)}. Allowed: {', '.join(sorted(allowed))}."
        )

    for key in _STR_KEYS:
        if key in data and not (isinstance(data[key], str) and data[key].strip()):
            raise ProjectError(f"'{key}' in {path} must be a non-empty string.")

    addons = data.get("custom_addons", [])
    if not isinstance(addons, list) or not all(isinstance(a, str) and a for a in addons):
        raise ProjectError(f"'custom_addons' in {path} must be a list of paths.")

    base = path.parent
    return Settings(
        config=_path(base, data.get("config")),
        database=data.get("database"),
        odoo_bin=_path(base, data.get("odoo_bin")),
        python=_path(base, data.get("python")),
        custom_addons=tuple((base / a).resolve() for a in addons),
    )


def odoo_version(project: Project) -> int | None:
    release = project.odoo_dir / "odoo" / "release.py"
    try:
        match = _VERSION_RE.search(release.read_text(encoding="utf-8"))
    except OSError:
        return None
    return int(match.group(1)) if match else None


def resolve_interpreter(project: Project) -> Interpreter:
    configured = project.settings.python
    if configured is not None:
        python = _python_in(configured)
        if python is None:
            raise ProjectError(f"Python from {PROJECT_FILE} not found: {configured}")
        return Interpreter(python, PROJECT_FILE)

    venv = os.environ.get("VIRTUAL_ENV")
    if venv:
        python = _python_in(Path(venv))
        if python is not None:
            return Interpreter(python, "$VIRTUAL_ENV")

    for name in (".venv", "venv"):
        python = _python_in(project.root / name)
        if python is not None:
            return Interpreter(python, f"./{name}")

    # orc's own Python only works when orc is installed inside the Odoo venv.
    if importlib.util.find_spec("psycopg2") is not None:
        return Interpreter(Path(sys.executable), "orc's own Python")

    raise ProjectError(
        "Cannot find the Python environment for this Odoo project. Activate its virtualenv, "
        f"create ./.venv, or set 'python' in {PROJECT_FILE}. Run 'orc doctor' for details."
    )


def _python_in(path: Path) -> Path | None:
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


def _path(base: Path, value: Any) -> Path | None:
    return (base / value).resolve() if value else None
