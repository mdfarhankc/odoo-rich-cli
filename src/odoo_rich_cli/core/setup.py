"""Detects the settings `orc init` writes: Python environment, database, Docker service."""

import json
import os
from dataclasses import dataclass
from pathlib import Path

from odoo_rich_cli.core import operations
from odoo_rich_cli.core.backend import LocalBackend
from odoo_rich_cli.core.context import Context
from odoo_rich_cli.core.odoo_conf import ODOO_CONF, OdooConf, read_conf
from odoo_rich_cli.core.process import capture
from odoo_rich_cli.core.project import (
    ODOO_BIN,
    PYTHON_PROBE,
    Interpreter,
    Project,
    ProjectError,
    min_python,
    odoo_version,
    python_in,
)

COMPOSE_FILES = ("compose.yaml", "compose.yml", "docker-compose.yml", "docker-compose.yaml")
PROJECT_VENV_NAMES = (".venv", "venv", "env")
PROBE_TIMEOUT = 30
MAX_SIBLINGS = 100


@dataclass(frozen=True)
class Candidate:
    venv: Path
    version: tuple[int, int] | None
    problem: str  # Empty when usable.

    @property
    def usable(self) -> bool:
        return not self.problem


@dataclass(frozen=True)
class Detection:
    content: str
    notes: list[str]
    odoo_version: int | None


def find_venvs(root: Path) -> list[Path]:
    """Virtualenvs inside the project and next to it (folders with a pyvenv.cfg)."""
    found = [root / name for name in PROJECT_VENV_NAMES if (root / name / "pyvenv.cfg").is_file()]
    try:
        siblings = sorted(p for p in root.parent.iterdir() if p.is_dir() and p != root)
    except OSError:
        siblings = []
    found += [p for p in siblings[:MAX_SIBLINGS] if (p / "pyvenv.cfg").is_file()]
    return found


def probe(venv: Path, odoo: int | None) -> Candidate:
    """Whether `venv` (a folder, or a python executable) can run this Odoo series."""
    python = python_in(venv)
    if python is None:
        return Candidate(venv, None, "no python executable")
    try:
        output = capture([str(python), "-c", PYTHON_PROBE], timeout=PROBE_TIMEOUT)
    except ProjectError as e:
        return Candidate(venv, None, str(e))
    if not output.ok:
        return Candidate(venv, None, "psycopg2 not installed (not an Odoo environment)")

    major, minor = (int(part) for part in output.stdout.strip().split("."))
    needed = min_python(odoo)
    problem = ""
    if (major, minor) < needed:
        problem = f"Python {major}.{minor} is older than {needed[0]}.{needed[1]}"
    return Candidate(venv, (major, minor), problem)


def choose(candidates: list[Candidate], root: Path, odoo: int | None) -> Candidate | None:
    """Prefer a venv named for the Odoo version (venv14), then one inside the project."""

    def rank(c: Candidate) -> tuple[int, int]:
        named = odoo is not None and str(odoo) in c.venv.name
        return (0 if named else 1, 0 if c.venv.parent == root else 1)

    usable = sorted((c for c in candidates if c.usable), key=rank)
    return usable[0] if usable else None


def compose_services(root: Path) -> tuple[list[str], list[str]]:
    """(services whose image is Odoo, all services) from `docker compose config`."""
    cmd = ["docker", "compose", "config", "--format", "json"]
    try:
        output = capture(cmd, cwd=root, timeout=PROBE_TIMEOUT)
    except ProjectError:
        return [], []
    if not output.ok:
        return [], []
    services: dict[str, dict[str, object]] = json.loads(output.stdout).get("services", {})
    odoo = [
        name
        for name, spec in services.items()
        if str(spec.get("image", "")).rsplit("/", 1)[-1].startswith("odoo")
    ]
    return odoo, sorted(services)


def detect(root: Path, python_override: Path | None = None) -> Detection:
    if (root / ODOO_BIN).is_file():
        return _detect_local(root, python_override)
    if any((root / name).is_file() for name in COMPOSE_FILES):
        return _detect_docker(root)
    raise ProjectError(
        f"No {ODOO_BIN} and no compose file in {root}. Run orc init in an Odoo project root."
    )


def _detect_local(root: Path, python_override: Path | None) -> Detection:
    odoo = odoo_version(Project(root=root, odoo_bin=root / ODOO_BIN))
    notes = [f"Odoo {odoo}.0" if odoo else "Odoo version not detected"]
    lines = [f'config = "{ODOO_CONF}"']

    python = _pick_python(root, odoo, python_override, notes)
    if python is not None:
        lines.append(f'python = "{_relative(python, root)}"')
    else:
        lines.append('# python = ".venv"')

    conf = _read_conf(root, notes)
    database = _single_database(root, python, conf, notes) if python and conf else None
    lines.append(f'database = "{database}"' if database else '# database = "my_database"')
    lines.append('# custom_addons = ["custom"]   # folders `orc fmt` and `orc lint` may change')
    return Detection(_settings_file(lines), notes, odoo)


def _pick_python(
    root: Path, odoo: int | None, override: Path | None, notes: list[str]
) -> Path | None:
    if override is not None:
        candidate = probe(override.resolve(), odoo)
        if not candidate.usable:
            raise ProjectError(f"--python {override}: {candidate.problem}")
        notes.append(f"Python: {candidate.venv} (given with --python)")
        return candidate.venv

    candidates = [probe(v, odoo) for v in find_venvs(root)]
    chosen = choose(candidates, root, odoo)
    if chosen is None:
        notes.append("Python: no usable virtualenv found; set 'python' by hand or use --python")
    else:
        notes.append(f"Python: {chosen.venv}")
    for c in candidates:
        version = f"Python {c.version[0]}.{c.version[1]}" if c.version else "unknown Python"
        status = "chosen" if c is chosen else ("usable" if c.usable else c.problem)
        notes.append(f"  {c.venv} ({version}): {status}")
    return chosen.venv if chosen else None


def _read_conf(root: Path, notes: list[str]) -> OdooConf | None:
    try:
        return read_conf(root / ODOO_CONF)
    except ProjectError as e:
        notes.append(str(e))
        return None


def _single_database(root: Path, venv: Path, conf: OdooConf, notes: list[str]) -> str | None:
    if conf.db_name:
        notes.append(f"Database: {conf.db_name} (from {ODOO_CONF})")
        return None  # Already configured; no need to repeat it.

    python = python_in(venv)
    assert python is not None
    project = Project(root=root, odoo_bin=root / ODOO_BIN)
    backend = LocalBackend(project, Interpreter(python, "init"), root / ODOO_CONF)
    result = operations.db_list(Context(project, backend, "", conf))
    if not result.success:
        notes.append(f"Database: could not list databases ({result.message.splitlines()[-1]})")
        return None
    names: list[str] = result.data or []
    if len(names) == 1:
        notes.append(f"Database: {names[0]} (the only one on the server)")
        return names[0]
    notes.append(f"Database: {len(names)} found ({', '.join(names)}); set 'database' by hand")
    return None


def _detect_docker(root: Path) -> Detection:
    odoo_services, services = compose_services(root)
    notes = []
    lines = [
        '# database = "my_database"',
        "",
        "[docker]",
    ]
    if len(odoo_services) == 1:
        notes.append(f"Docker: service '{odoo_services[0]}' runs an Odoo image")
        lines.append(f'service = "{odoo_services[0]}"')
    else:
        found = ", ".join(odoo_services or services) or "none (is Docker running?)"
        notes.append(f"Docker: set 'service' by hand; candidates: {found}")
        lines.append('service = "odoo"   # the compose service running Odoo')
    lines.append('# command = ["/entrypoint.sh", "odoo"]   # default, for the official image')
    return Detection(_settings_file(lines), notes, None)


def _settings_file(lines: list[str]) -> str:
    return "\n".join(
        [
            "# orc project settings. Every key is optional; paths are relative to this file.",
            *lines,
            "",
            "# [commands]",
            '# um = "module upgrade my_module"   # run it with: orc -C um',
            "",
        ]
    )


def _relative(path: Path, root: Path) -> str:
    try:
        rel = os.path.relpath(path, root)
    except ValueError:  # Different drive on Windows.
        rel = str(path)
    return rel.replace(os.sep, "/")
