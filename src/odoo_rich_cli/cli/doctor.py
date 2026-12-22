import json
import os
import re
import shutil
import socket
import subprocess
from dataclasses import replace
from pathlib import Path
from typing import Literal

import typer

from odoo_rich_cli import ui
from odoo_rich_cli.cli._common import ConfigOpt, DatabaseOpt, JsonOpt, RootOptions
from odoo_rich_cli.core.backend import DockerBackend, explain_docker_failure
from odoo_rich_cli.core.context import resolve_context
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
from odoo_rich_cli.core.runner import load_script, run_script

Row = tuple[str, bool | None, str]
Status = Literal["ok", "fail", "warn"]
PROBE_TIMEOUT = 30
MIN_WKHTMLTOPDF = (0, 12, 0)

# Runs under the project's interpreter (Python 3.6+), reading connection params from stdin.
_PG_PROBE = """\
import json, sys
import psycopg2
p = json.loads(sys.stdin.read())
database = p.pop("database")
kwargs = {k: v for k, v in p.items() if v}
out = {}
conn = psycopg2.connect(dbname="postgres", connect_timeout=5, **kwargs)
out["postgres"] = conn.server_version
conn.close()
if database:
    try:
        conn = psycopg2.connect(dbname=database, connect_timeout=5, **kwargs)
        cur = conn.cursor()
        cur.execute("SELECT latest_version FROM ir_module_module WHERE name = 'base'")
        row = cur.fetchone()
        out["db_version"] = row[0] if row else None
        conn.close()
    except Exception as e:
        out["db_error"] = str(e).strip().splitlines()[0]
print(json.dumps(out))
"""

_PY_PROBE = "import sys, psycopg2; print('%d.%d' % sys.version_info[:2])"


def doctor(
    ctx: typer.Context,
    config: ConfigOpt = None,
    database: DatabaseOpt = None,
    as_json: JsonOpt = False,
) -> None:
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
        _report(rows, as_json)
        return

    rows.append(("Project", True, str(project.root)))
    rows.append(
        (PROJECT_FILE, True, str(project.settings_file))
        if project.settings_file
        else (PROJECT_FILE, None, "not found (optional; create one with orc init)")
    )
    if project.is_docker:
        _docker_rows(config, database, rows)
    else:
        _local_rows(project, config, database, rows)

    uv = shutil.which("uv")
    rows.append(("uv", True, uv) if uv else ("uv", None, "not on PATH (needed for fmt and lint)"))
    _report(rows, as_json)


# --- local projects ---


def _local_rows(
    project: Project, config: str | None, database: str | None, rows: list[Row]
) -> None:
    version = odoo_version(project)
    rows.append(_version_row(version, "could not read odoo/release.py"))

    python = _interpreter_row(project, rows)
    conf = _conf_rows(project, config, database, rows)
    if conf is None:
        return
    db = database or project.settings.database or conf.db_name
    if python is not None:
        probe = _postgres_probe(project, python, conf, db)
        rows.extend(_database_rows(probe, db, version))
    rows.append(_wkhtmltopdf_row(*_local_wkhtmltopdf(conf), version))
    rows.append(_port_row(conf.http_port))


def _version_row(version: int | None, unknown: str) -> Row:
    if version is None:
        return ("Odoo version", None, unknown)
    if version < MIN_ODOO_VERSION:
        return ("Odoo version", None, f"{version}.0 (orc supports {MIN_ODOO_VERSION}.0 and later)")
    return ("Odoo version", True, f"{version}.0")


def _interpreter_row(project: Project, rows: list[Row]) -> Interpreter | None:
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


def _postgres_probe(
    project: Project, python: Interpreter, conf: OdooConf, database: str
) -> dict[str, object]:
    params = {
        "host": conf.db_host,
        "port": conf.db_port,
        "user": conf.db_user,
        "password": conf.db_password,
        "database": database,
    }
    ok, output = _probe(python, ["-c", _PG_PROBE], stdin=json.dumps(params), cwd=project.root)
    if not ok:
        return {"error": output}
    result: dict[str, object] = json.loads(output)
    return result


def _local_wkhtmltopdf(conf: OdooConf) -> tuple[str | None, str]:
    # Same lookup as Odoo's find_in_path: PATH, then bin_path from odoo.conf.
    search = os.environ.get("PATH", os.defpath)
    if conf.bin_path:
        search += os.pathsep + conf.bin_path
    path = shutil.which("wkhtmltopdf", path=search)
    if path is None:
        return None, ""
    try:
        proc = subprocess.run(
            [path, "--version"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=PROBE_TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        return path, f"error: {e}"
    return path, (proc.stdout or proc.stderr).strip()


def _port_row(port: int) -> Row:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return ("Port", None, f"{port} is in use (Odoo already running?)")
    except OSError:
        return ("Port", True, f"{port} is free")


# --- Docker projects ---


def _docker_rows(config: str | None, database: str | None, rows: list[Row]) -> None:
    ctx = resolve_context(config, database, need_db=False)
    backend = ctx.backend
    assert isinstance(backend, DockerBackend)
    rows.append(("Backend", True, backend.describe()))

    running, detail = backend.is_running()
    if not running:
        rows.append(("Service", False, explain_docker_failure(detail) or detail))
        return
    rows.append(("Service", True, detail))

    version = backend.odoo_version()
    rows.append(_version_row(version, "could not run 'odoo --version' in the container"))
    rows.append(
        ("Database", True, ctx.database)
        if ctx.database
        else ("Database", None, "none set (pass -d)")
    )

    # Probe without a database so the shell never loads a registry from a mismatched version.
    result = run_script(
        replace(ctx, database=""),
        load_script("doctor_probe"),
        {"database": ctx.database},
        needs_env=False,
    )
    if not result.success:
        rows.append(("PostgreSQL", False, result.message.splitlines()[-1]))
        return
    probe: dict[str, object] = result.data or {}
    rows.extend(_database_rows(probe, ctx.database, version))
    path = probe.get("wkhtmltopdf")
    rows.append(
        _wkhtmltopdf_row(
            str(path) if path else None, str(probe.get("wkhtmltopdf_version", "")), version
        )
    )


# --- shared checks ---


def _database_rows(probe: dict[str, object], database: str, version: int | None) -> list[Row]:
    if "error" in probe:
        return [("PostgreSQL", False, str(probe["error"]))]
    rows: list[Row] = [("PostgreSQL", True, f"connected (server {probe.get('postgres')})")]
    if not database:
        return rows
    if "db_error" in probe:
        return [
            *rows,
            ("Database version", False, f"cannot open '{database}': {probe['db_error']}"),
        ]
    db_version = probe.get("db_version")
    if not db_version:
        return [
            *rows,
            ("Database version", None, f"'{database}' has no base module (not an Odoo database?)"),
        ]
    series = ".".join(str(db_version).split(".")[:2])
    if version is not None and series != f"{version}.0":
        return [
            *rows,
            (
                "Database version",
                False,
                f"'{database}' is {series}, code is {version}.0 (needs migration)",
            ),
        ]
    return [*rows, ("Database version", True, f"{series} ({database})")]


def _wkhtmltopdf_row(path: str | None, output: str, odoo: int | None) -> Row:
    name = "wkhtmltopdf"
    if path is None:
        return (name, None, "not found on PATH or bin_path: PDF reports will not work")
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", output)
    if match is None:
        return (name, None, f"{path}: could not read version ({output[:60]})")
    version = tuple(int(x) for x in match.groups())
    text = ".".join(match.groups())
    if version < MIN_WKHTMLTOPDF:
        return (name, False, f"{text} at {path}: Odoo needs 0.12.0 or later")
    patched = "patched qt" in output.lower()
    if not patched and (odoo is None or odoo >= 19):
        return (name, None, f"{text} at {path}: not the patched-Qt build; multi-document PDFs fail")
    return (name, True, f"{text}{' (patched qt)' if patched else ''} at {path}")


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


def _report(rows: list[Row], as_json: bool) -> None:
    statuses: dict[bool | None, Status] = {True: "ok", False: "fail", None: "warn"}
    if as_json:
        ui.print_json(
            [
                {"check": name, "status": statuses[passed], "detail": detail}
                for name, passed, detail in rows
            ]
        )
    else:
        ui.render_checks(rows)
    if any(passed is False for _, passed, _ in rows):
        raise typer.Exit(1)
