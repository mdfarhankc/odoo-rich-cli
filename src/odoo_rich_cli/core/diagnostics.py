"""The checks behind `orc doctor`."""

import json
import os
import re
import shutil
import socket
from typing import NamedTuple

from odoo_rich_cli.core.backend import DockerBackend
from odoo_rich_cli.core.context import conf_path, database_name, resolve_context
from odoo_rich_cli.core.odoo_conf import ODOO_CONF, OdooConf, addons_dir, read_conf
from odoo_rich_cli.core.process import capture
from odoo_rich_cli.core.project import (
    MIN_ODOO_VERSION,
    PROJECT_FILE,
    PYTHON_PROBE,
    Interpreter,
    Project,
    ProjectError,
    find_project,
    odoo_version,
    resolve_interpreter,
)
from odoo_rich_cli.core.runner import load_script, run_script

PROBE_TIMEOUT = 30
MIN_WKHTMLTOPDF = (0, 12, 0)
PATCHED_QT_SINCE = 19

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


class Check(NamedTuple):
    name: str
    passed: bool | None  # None is a warning.
    detail: str


def diagnose(config: str | None, database: str | None) -> list[Check]:
    try:
        project = find_project()
    except ProjectError as e:
        return [Check("Project", False, str(e))]

    if project.settings_file:
        settings = Check(PROJECT_FILE, True, str(project.settings_file))
    else:
        settings = Check(PROJECT_FILE, None, "not found (optional; create one with orc init)")
    checks = _docker_checks if project.is_docker else _local_checks
    return [
        Check("Project", True, str(project.root)),
        settings,
        *checks(project, config, database),
        _uv_check(),
    ]


def port_in_use(port: int) -> bool:
    """True when something on this machine accepts connections on `port`."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def _local_checks(project: Project, config: str | None, database: str | None) -> list[Check]:
    version = odoo_version(project)
    checks = [version_check(version, "could not read odoo/release.py")]

    python, check = _python_check(project)
    checks.append(check)
    path = conf_path(project, config)
    try:
        conf = read_conf(path)
    except ProjectError as e:
        return [*checks, Check(ODOO_CONF, False, str(e))]

    name = database_name(project, conf, database)
    checks += [
        Check(ODOO_CONF, True, str(path)),
        _database_name_check(name),
        _addons_check(project, conf),
    ]
    if python is not None:
        checks += database_checks(_probe_postgres(project, python, conf, name), name, version)
    checks += [
        wkhtmltopdf_check(*_find_wkhtmltopdf(conf), version),
        port_check(conf.http_port),
    ]
    return checks


def _docker_checks(_project: Project, config: str | None, database: str | None) -> list[Check]:
    ctx = resolve_context(config, database, need_db=False)
    backend = ctx.backend
    assert isinstance(backend, DockerBackend)

    running, detail = backend.is_running()
    checks = [Check("Backend", True, backend.describe()), Check("Service", running, detail)]
    if not running:
        return checks

    version = backend.odoo_version()
    checks += [
        version_check(version, "could not run 'odoo --version' in the container"),
        _database_name_check(ctx.database),
    ]
    result = run_script(
        ctx, load_script("doctor_probe"), {"database": ctx.database}, needs_env=False
    )
    if not result.success:
        return [*checks, Check("PostgreSQL", False, result.message.splitlines()[-1])]
    probe: dict[str, str | None] = result.data or {}
    return [
        *checks,
        *database_checks(probe, ctx.database, version),
        wkhtmltopdf_check(
            probe.get("wkhtmltopdf"), probe.get("wkhtmltopdf_version") or "", version
        ),
    ]


def version_check(version: int | None, unknown: str) -> Check:
    if version is None:
        return Check("Odoo version", None, unknown)
    if version < MIN_ODOO_VERSION:
        supported = f"orc supports {MIN_ODOO_VERSION}.0 and later"
        return Check("Odoo version", None, f"{version}.0 ({supported})")
    return Check("Odoo version", True, f"{version}.0")


def _python_check(project: Project) -> tuple[Interpreter | None, Check]:
    try:
        python = resolve_interpreter(project)
        output = capture([str(python.path), "-c", PYTHON_PROBE], timeout=PROBE_TIMEOUT)
    except ProjectError as e:
        return None, Check("Python", False, str(e))
    where = f"{python.path} ({python.source})"
    if not output.ok:
        return None, Check("Python", False, f"{where}: {output.error}")
    return python, Check("Python", True, f"{output.text} at {where}")


def _database_name_check(name: str) -> Check:
    return Check("Database", True, name) if name else Check("Database", None, "none set (pass -d)")


def _addons_check(project: Project, conf: OdooConf) -> Check:
    missing = [p for p in conf.addons_path if not addons_dir(project.root, p).is_dir()]
    if missing:
        return Check("Addons paths", False, "missing: " + ", ".join(missing))
    return Check("Addons paths", True, f"{len(conf.addons_path)} path(s) found")


def _probe_postgres(
    project: Project, python: Interpreter, conf: OdooConf, database: str
) -> dict[str, str | None]:
    params = {
        "host": conf.db_host,
        "port": conf.db_port,
        "user": conf.db_user,
        "password": conf.db_password,
        "database": database,
    }
    cmd = [str(python.path), "-c", _PG_PROBE]
    try:
        output = capture(cmd, cwd=project.root, stdin=json.dumps(params), timeout=PROBE_TIMEOUT)
    except ProjectError as e:
        return {"error": str(e)}
    if not output.ok:
        return {"error": output.error}
    probe: dict[str, str | None] = json.loads(output.stdout)
    return probe


def database_checks(
    probe: dict[str, str | None], database: str, version: int | None
) -> list[Check]:
    if "error" in probe:
        return [Check("PostgreSQL", False, str(probe["error"]))]
    connected = Check("PostgreSQL", True, f"connected (server {probe.get('postgres')})")
    if not database:
        return [connected]
    return [connected, Check("Database version", *_compare_series(probe, database, version))]


def _compare_series(
    probe: dict[str, str | None], database: str, version: int | None
) -> tuple[bool | None, str]:
    if "db_error" in probe:
        return False, f"cannot open '{database}': {probe['db_error']}"
    db_version = probe.get("db_version")
    if not db_version:
        return None, f"'{database}' has no base module (not an Odoo database?)"
    series = ".".join(db_version.split(".")[:2])
    if version is not None and series != f"{version}.0":
        return False, f"'{database}' is {series}, code is {version}.0 (needs migration)"
    return True, f"{series} ({database})"


def _find_wkhtmltopdf(conf: OdooConf) -> tuple[str | None, str]:
    # Same lookup as Odoo's find_in_path: PATH, then bin_path from odoo.conf.
    search = os.environ.get("PATH", os.defpath)
    if conf.bin_path:
        search += os.pathsep + conf.bin_path
    path = shutil.which("wkhtmltopdf", path=search)
    if path is None:
        return None, ""
    try:
        return path, capture([path, "--version"], timeout=PROBE_TIMEOUT).text
    except ProjectError as e:
        return path, str(e)


def wkhtmltopdf_check(path: str | None, output: str, odoo: int | None) -> Check:
    name = "wkhtmltopdf"
    if path is None:
        return Check(name, None, "not found on PATH or bin_path: PDF reports will not work")
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", output)
    if match is None:
        return Check(name, None, f"{path}: could not read version ({output[:60]})")
    found = f"{match.group()} at {path}"
    if tuple(int(part) for part in match.groups()) < MIN_WKHTMLTOPDF:
        return Check(name, False, f"{found}: Odoo needs 0.12.0 or later")
    if "patched qt" in output.lower():
        return Check(name, True, f"{match.group()} (patched qt) at {path}")
    if odoo is None or odoo >= PATCHED_QT_SINCE:
        return Check(name, None, f"{found}: not the patched-Qt build; multi-document PDFs fail")
    return Check(name, True, found)


def port_check(port: int) -> Check:
    if port_in_use(port):
        return Check("Port", None, f"{port} is in use (Odoo already running?)")
    return Check("Port", True, f"{port} is free")


def _uv_check() -> Check:
    path = shutil.which("uv")
    if path is None:
        return Check("uv", None, "not on PATH (needed for fmt and lint)")
    return Check("uv", True, path)
