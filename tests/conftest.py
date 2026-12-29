import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from odoo_rich_cli.core.context import Context, resolve_context

# Mirrors odoo/cli/shell.py (14.0 to 19.0): with non-TTY stdin the whole input is exec()'d in
# one namespace dict. With a database it first loads the registry and reads the current user,
# which fails when the code has columns the database lacks; with -d "" it does neither.
FAKE_ODOO_BIN = r"""
import json, os, sys

args = sys.argv[1:]
root = os.path.dirname(os.path.abspath(__file__))
db_file = os.path.join(root, "fake_db.json")

def load():
    if not os.path.exists(db_file):
        return {"states": {}, "schema_behind": False}
    with open(db_file, encoding="utf-8") as f:
        return json.load(f)

if args and args[0] == "shell":
    namespace = {"odoo": None, "openerp": None}
    database = args[args.index("-d") + 1] if "-d" in args else ""
    if database:
        if load()["schema_behind"]:
            sys.exit(
                "Traceback (most recent call last):\n"
                "psycopg2.errors.UndefinedColumn: column res_partner.new_field does not exist\n"
                "LINE 1: SELECT res_partner.new_field"
            )
        class _Cr:
            dbname = database
            def commit(self):
                pass
        class _Env:
            cr = _Cr()
        namespace["env"] = _Env()
    print("2026-12-21 10:00:00,000 1 INFO odoo: startup noise", file=sys.stderr)
    exec(sys.stdin.read(), namespace)
else:
    with open(os.environ["FAKE_ODOO_LOG"], "w", encoding="utf-8") as f:
        json.dump({"args": args, "cwd": os.getcwd()}, f)
    for arg in args:
        if arg.startswith("--i18n-export="):
            with open(arg.split("=", 1)[1], "w", encoding="utf-8") as out:
                out.write('msgid ""\n')
    code = int(os.environ.get("FAKE_ODOO_EXIT", "0"))
    broken = os.environ.get("FAKE_ODOO_SKIPS", "").split(",")
    if code == 0 and ("-i" in args or "-u" in args):
        db = load()
        names = args[args.index("-i" if "-i" in args else "-u") + 1].split(",")
        db["states"].update({n: "installed" for n in names if n not in broken})
        db["schema_behind"] = False
        with open(db_file, "w", encoding="utf-8") as f:
            json.dump(db, f)
    if code:
        print("odoo.tools.convert.ParseError: while parsing views.xml", file=sys.stderr)
    sys.exit(code)
"""

# The two queries orc runs without a registry, answered from fake_db.json.
FAKE_SQL_DB = r"""
import json, os

class _Cursor:
    def execute(self, query, params=None):
        with open(os.path.join(os.path.dirname(__file__), "..", "fake_db.json")) as f:
            states = json.load(f)["states"]
        assert "ir_module_module" in query
        self.rows = [(n, s) for n, s in states.items() if n in params[0]]
    def fetchall(self):
        return self.rows
    def close(self):
        pass

class _Connection:
    def cursor(self):
        return _Cursor()

def db_connect(name):
    assert name, "no database name"
    return _Connection()
"""


@pytest.fixture
def fake_db(project: Path) -> Callable[..., None]:
    """Sets module states, and whether the code is ahead of the database schema."""

    def write(states: dict[str, str], *, schema_behind: bool = False) -> None:
        data = {"states": states, "schema_behind": schema_behind}
        (project / "fake_db.json").write_text(json.dumps(data), encoding="utf-8")

    return write


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A minimal Odoo 17 project in tmp_path, used as the working directory."""
    (tmp_path / "odoo-bin").write_text(FAKE_ODOO_BIN, encoding="utf-8")
    (tmp_path / "odoo").mkdir()
    (tmp_path / "odoo" / "release.py").write_text(
        "version_info = (17, 0, 0, FINAL, 0, '')\n", encoding="utf-8"
    )
    (tmp_path / "odoo" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "odoo" / "sql_db.py").write_text(FAKE_SQL_DB, encoding="utf-8")
    (tmp_path / "odoo.conf").write_text("[options]\ndb_name = test_db\n", encoding="utf-8")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("VIRTUAL_ENV", str(Path(sys.executable).parent.parent))
    monkeypatch.setenv("FAKE_ODOO_LOG", str(tmp_path / "odoo-bin.log"))
    return tmp_path


@pytest.fixture
def ctx(project: Path) -> Context:
    return resolve_context()


@pytest.fixture
def odoo_log(project: Path) -> Callable[[], dict[str, Any]]:
    """Reads what the fake odoo-bin was called with (non-shell commands)."""

    def read() -> dict[str, Any]:
        data: dict[str, Any] = json.loads((project / "odoo-bin.log").read_text(encoding="utf-8"))
        return data

    return read
