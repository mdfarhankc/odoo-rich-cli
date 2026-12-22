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
_DOCKER_KEYS = ("service", "compose_files", "command", "config")
DEFAULT_DOCKER_COMMAND = ("/entrypoint.sh", "odoo")


class ProjectError(Exception):
    pass


@dataclass(frozen=True)
class DockerSettings:
    service: str
    compose_files: tuple[Path, ...] = ()
    # The official image's entrypoint adds the DB connection arguments; exec bypasses it.
    command: tuple[str, ...] = DEFAULT_DOCKER_COMMAND
    config: str | None = None


@dataclass(frozen=True)
class Settings:
    """Values from .orc.toml, with paths resolved against the file's directory."""

    config: Path | None = None
    database: str | None = None
    odoo_bin: Path | None = None
    python: Path | None = None
    custom_addons: tuple[Path, ...] = ()
    docker: DockerSettings | None = None


@dataclass(frozen=True)
class Project:
    root: Path
    odoo_bin: Path | None
    settings: Settings = field(default_factory=Settings)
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


def load_settings(path: Path) -> Settings:
    try:
        with path.open("rb") as f:
            data = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise ProjectError(f"Invalid TOML in {path}: {e}") from e

    allowed = {*_STR_KEYS, "custom_addons", "docker"}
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
        docker=_docker_settings(path, data["docker"]) if "docker" in data else None,
    )


def _docker_settings(path: Path, data: Any) -> DockerSettings:
    if not isinstance(data, dict):
        raise ProjectError(f"[docker] in {path} must be a table.")
    unknown = sorted(set(data) - set(_DOCKER_KEYS))
    if unknown:
        raise ProjectError(
            f"Unknown key(s) in [docker] in {path}: {', '.join(unknown)}. "
            f"Allowed: {', '.join(_DOCKER_KEYS)}."
        )
    service = data.get("service")
    if not (isinstance(service, str) and service.strip()):
        raise ProjectError(f"[docker] in {path} needs 'service', the compose service running Odoo.")
    for key in ("compose_files", "command"):
        value = data.get(key, [])
        if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
            raise ProjectError(f"'{key}' in [docker] in {path} must be a list of strings.")
    if "command" in data and not data["command"]:
        raise ProjectError(f"'command' in [docker] in {path} must not be empty.")
    config = data.get("config")
    if config is not None and not (isinstance(config, str) and config.strip()):
        raise ProjectError(f"'config' in [docker] in {path} must be a non-empty string.")

    return DockerSettings(
        service=service,
        compose_files=tuple((path.parent / f).resolve() for f in data.get("compose_files", [])),
        command=tuple(data.get("command", DEFAULT_DOCKER_COMMAND)),
        config=config,
    )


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
