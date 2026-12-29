"""Detects the settings `orc init` writes: Python environment, database, Docker service."""

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from odoo_rich_cli.core import operations
from odoo_rich_cli.core.backend import LocalBackend
from odoo_rich_cli.core.context import Context
from odoo_rich_cli.core.odoo_conf import ODOO_CONF, OdooConf, read_conf
from odoo_rich_cli.core.project import ODOO_BIN, Interpreter, Project, ProjectError, odoo_version

COMPOSE_FILES = ("compose.yaml", "compose.yml", "docker-compose.yml", "docker-compose.yaml")
PROJECT_VENV_NAMES = (".venv", "venv", "env")
PROBE_TIMEOUT = 30
MAX_SIBLINGS = 100

# Runs under each candidate Python, which may be as old as 3.6.
_PROBE = "import sys, psycopg2; print('%d.%d' % sys.version_info[:2])"


@dataclass(frozen=True)
class Candidate:
    venv: Path
    python: Path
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


def min_python(odoo: int | None) -> tuple[int, int]:
    """Oldest Python the Odoo series supports (setup.py python_requires)."""
    if odoo is None or odoo <= 14:
        return (3, 6)
    if odoo <= 16:
        return (3, 7)
    return (3, 10)


def find_venvs(root: Path) -> list[Path]:
    """Virtualenvs inside the project and next to it (folders with a pyvenv.cfg)."""
    found = [root / name for name in PROJECT_VENV_NAMES if (root / name / "pyvenv.cfg").is_file()]
    try:
        siblings = sorted(p for p in root.parent.iterdir() if p.is_dir() and p != root)
    except OSError:
        siblings = []
    found += [p for p in siblings[:MAX_SIBLINGS] if (p / "pyvenv.cfg").is_file()]
    return found


def venv_python(venv: Path) -> Path | None:
    for rel in ("Scripts/python.exe", "bin/python"):
        if (venv / rel).is_file():
            return venv / rel
    return None


def probe(venv: Path, odoo: int | None) -> Candidate:
    python = venv_python(venv)
    if python is None:
        return Candidate(venv, venv, None, "no python executable")
    try:
        proc = subprocess.run(
            [str(python), "-c", _PROBE],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=PROBE_TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        return Candidate(venv, python, None, f"cannot run: {e}")
    if proc.returncode != 0:
        return Candidate(venv, python, None, "psycopg2 not installed (not an Odoo environment)")
    try:
        major, minor = (int(x) for x in proc.stdout.strip().split("."))
    except ValueError:
        return Candidate(venv, python, None, f"unexpected output: {proc.stdout.strip()[:60]}")

    needed = min_python(odoo)
    if (major, minor) < needed:
        return Candidate(
            venv,
            python,
            (major, minor),
            f"Python {major}.{minor} is older than {needed[0]}.{needed[1]}",
        )
    return Candidate(venv, python, (major, minor), "")


def choose(candidates: list[Candidate], root: Path, odoo: int | None) -> Candidate | None:
    """Prefer a venv named for the Odoo version (venv14), then one inside the project."""

    def rank(c: Candidate) -> tuple[int, int]:
        named = odoo is not None and str(odoo) in c.venv.name
        return (0 if named else 1, 0 if c.venv.parent == root else 1)

    usable = sorted((c for c in candidates if c.usable), key=rank)
    return usable[0] if usable else None


def compose_services(root: Path) -> tuple[list[str], list[str]]:
    """(services whose image is Odoo, all services) from `docker compose config`."""
    try:
        proc = subprocess.run(
            ["docker", "compose", "config", "--format", "json"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            cwd=root,
            timeout=PROBE_TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired):
        return [], []
    if proc.returncode != 0:
        return [], []
    services: dict[str, dict[str, object]] = json.loads(proc.stdout).get("services", {})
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
    lines = ["# orc project settings. Every key is optional; paths are relative to this file."]
    lines.append(f'config = "{ODOO_CONF}"')

    python = _pick_python(root, odoo, python_override, notes)
    if python is not None:
        lines.append(f'python = "{_relative(python, root)}"')
    else:
        lines.append('# python = ".venv"')

    conf = _read_conf(root, notes)
    database = _single_database(root, python, conf, notes) if python and conf else None
    lines.append(f'database = "{database}"' if database else '# database = "my_database"')
    lines.append('# custom_addons = ["custom"]   # folders `orc fmt` and `orc lint` may change')
    lines += ["", "# [commands]", '# um = "module upgrade my_module"   # run it with: orc -C um']
    return Detection("\n".join(lines) + "\n", notes, odoo)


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

    python = venv_python(venv)
    assert python is not None
    project = Project(root=root, odoo_bin=root / ODOO_BIN)
    backend = LocalBackend(project, Interpreter(python, "init"), conf.path)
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
        "# orc project settings. Every key is optional; paths are relative to this file.",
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
    lines += ["", "# [commands]", '# um = "module upgrade my_module"   # run it with: orc -C um']
    return Detection("\n".join(lines) + "\n", notes, None)


def _relative(path: Path, root: Path) -> str:
    try:
        rel = os.path.relpath(path, root)
    except ValueError:  # Different drive on Windows.
        rel = str(path)
    return rel.replace(os.sep, "/")
