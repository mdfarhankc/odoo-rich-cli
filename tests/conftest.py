import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from odoo_rich_cli.core.context import Context, resolve_context

# Mirrors odoo/cli/shell.py (14.0 to 18.0): with non-TTY stdin the whole input is exec()'d
# in one namespace dict, and `env` only exists when a database is given.
FAKE_ODOO_BIN = r"""
import json, os, sys

args = sys.argv[1:]
if args and args[0] == "shell":
    namespace = {"odoo": None, "openerp": None}
    if "-d" in args:
        class _Cr:
            dbname = args[args.index("-d") + 1]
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
    sys.exit(int(os.environ.get("FAKE_ODOO_EXIT", "0")))
"""


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A minimal Odoo 17 project in tmp_path, used as the working directory."""
    (tmp_path / "odoo-bin").write_text(FAKE_ODOO_BIN, encoding="utf-8")
    (tmp_path / "odoo").mkdir()
    (tmp_path / "odoo" / "release.py").write_text(
        "version_info = (17, 0, 0, FINAL, 0, '')\n", encoding="utf-8"
    )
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
