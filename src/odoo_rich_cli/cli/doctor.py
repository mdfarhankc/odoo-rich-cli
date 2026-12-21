import json
import os
import shutil
import subprocess
from pathlib import Path

import typer

from odoo_rich_cli import ui
from odoo_rich_cli.cli._common import ConfigOpt, DatabaseOpt, RootOptions
from odoo_rich_cli.core.odoo_conf import ODOO_CONF, OdooConf, read_conf
from odoo_rich_cli.core.project import (
    MIN_ODOO_VERSION,
    PROJECT_FILE,
    Interpreter,
    Project,
    ProjectError,
    find_project,
    odoo_version,
    resolve_interpreter,
)

Row = tuple[str, bool | None, str]
PROBE_TIMEOUT = 30

# Runs under the project's interpreter (Python 3.6+), reading connection params from stdin.
_PG_PROBE = """\
import json, sys
import psycopg2
p = json.loads(sys.stdin.read())
kwargs = {k: v for k, v in p.items() if v}
conn = psycopg2.connect(dbname="postgres", connect_timeout=5, **kwargs)
print(conn.server_version)
conn.close()
"""

_PY_PROBE = "import sys, psycopg2; print('%d.%d' % sys.version_info[:2])"


def doctor(ctx: typer.Context, config: ConfigOpt = None, database: DatabaseOpt = None) -> None:
    """Check that orc can find and run this Odoo project."""
    root = ctx.find_root().obj
    if isinstance(root, RootOptions):
        config = config or root.config
        database = database or root.database

    rows: list[Row] = []
    try:
        project = find_project()
    except ProjectError as e:
        rows.append(("Project", False, str(e)))
        _report(rows)
        return

    rows.append(("Project", True, str(project.root)))
    rows.append(
        (PROJECT_FILE, True, str(project.settings_file))
        if project.settings_file
        else (PROJECT_FILE, None, "not found (optional)")
    )
    rows.append(_version_row(project))

    python = _interpreter_rows(project, rows)
    conf = _conf_rows(project, config, database, rows)
    if python is not None and conf is not None:
        rows.append(_postgres_row(project, python, conf))

    uv = shutil.which("uv")
    rows.append(("uv", True, uv) if uv else ("uv", None, "not on PATH (needed for fmt and lint)"))
    _report(rows)


def _version_row(project: Project) -> Row:
    version = odoo_version(project)
    if version is None:
        return ("Odoo version", None, "could not read odoo/release.py")
    if version < MIN_ODOO_VERSION:
        return ("Odoo version", None, f"{version}.0 (orc supports {MIN_ODOO_VERSION}.0 and later)")
    return ("Odoo version", True, f"{version}.0")


def _interpreter_rows(project: Project, rows: list[Row]) -> Interpreter | None:
    try:
        python = resolve_interpreter(project)
    except ProjectError as e:
        rows.append(("Python", False, str(e)))
        return None

    ok, output = _probe(python, ["-c", _PY_PROBE])
    if not ok:
        rows.append(("Python", False, f"{python.path} ({python.source}): {output}"))
        return None
    rows.append(("Python", True, f"{output} at {python.path} ({python.source})"))
    return python


def _conf_rows(
    project: Project, config: str | None, database: str | None, rows: list[Row]
) -> OdooConf | None:
    path = Path(config).resolve() if config else project.settings.config or project.root / ODOO_CONF
    try:
        conf = read_conf(path)
    except ProjectError as e:
        rows.append((ODOO_CONF, False, str(e)))
        return None
    rows.append((ODOO_CONF, True, str(conf.path)))

    db = database or project.settings.database or conf.db_name
    rows.append(("Database", True, db) if db else ("Database", None, "none set (pass -d)"))

    missing = [p for p in conf.addons_path if not _addons_dir(project, p).is_dir()]
    if missing:
        rows.append(("Addons paths", False, "missing: " + ", ".join(missing)))
    else:
        rows.append(("Addons paths", True, f"{len(conf.addons_path)} path(s) found"))
    return conf


def _addons_dir(project: Project, value: str) -> Path:
    # Mirrors Odoo: expand ~ and $VARS; relative paths resolve from the working directory,
    # which orc sets to the project root.
    return project.root / os.path.expandvars(os.path.expanduser(value))


def _postgres_row(project: Project, python: Interpreter, conf: OdooConf) -> Row:
    params = {
        "host": conf.db_host,
        "port": conf.db_port,
        "user": conf.db_user,
        "password": conf.db_password,
    }
    ok, output = _probe(python, ["-c", _PG_PROBE], stdin=json.dumps(params), cwd=project.root)
    return (
        ("PostgreSQL", True, f"connected (server {output})")
        if ok
        else ("PostgreSQL", False, output)
    )


def _probe(
    python: Interpreter, args: list[str], *, stdin: str = "", cwd: Path | None = None
) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            [str(python.path), *args],
            input=stdin,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=PROBE_TIMEOUT,
            cwd=cwd,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    if proc.returncode != 0:
        lines = (proc.stderr.strip() or proc.stdout.strip()).splitlines()
        return False, lines[-1] if lines else f"exit code {proc.returncode}"
    return True, proc.stdout.strip()


def _report(rows: list[Row]) -> None:
    ui.render_checks(rows)
    if any(passed is False for _, passed, _ in rows):
        raise typer.Exit(1)
