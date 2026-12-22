"""Runs the payload scripts in-process against a small fake of the ORM calls they use."""

import sys
import types
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

import pytest

from odoo_rich_cli.core.runner import load_script


@dataclass
class Record:
    name: str
    state: str = "installed"
    active: bool = True
    id: int = 0


@dataclass
class Recordset:
    records: list[Record]
    calls: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.records)

    def __len__(self) -> int:
        return len(self.records)

    def __iter__(self) -> Iterator[Record]:
        return iter(self.records)

    @property
    def ids(self) -> list[int]:
        return [r.id for r in self.records]

    def mapped(self, attr: str) -> list[Any]:
        return [getattr(r, attr) for r in self.records]

    def filtered(self, fn: Callable[[Record], bool]) -> "Recordset":
        return Recordset([r for r in self.records if fn(r)], self.calls)

    def sudo(self) -> "Recordset":
        return self

    def search(self, domain: list[Any], **_: Any) -> "Recordset":
        records = self.records
        for field_name, op, value in domain:
            if op == "in":
                records = [r for r in records if getattr(r, field_name) in value]
            elif op == "=":
                records = [r for r in records if getattr(r, field_name) == value]
        return Recordset(records, self.calls)

    def write(self, values: dict[str, Any]) -> None:
        for r in self.records:
            for k, v in values.items():
                setattr(r, k, v)

    def button_immediate_install(self) -> None:
        self.calls.append("install:" + ",".join(self.mapped("name")))

    def button_immediate_upgrade(self) -> None:
        self.calls.append("upgrade:" + ",".join(self.mapped("name")))

    def button_immediate_uninstall(self) -> None:
        self.calls.append("uninstall:" + ",".join(self.mapped("name")))

    def update_list(self) -> list[int]:
        return [3, 1]


class Cursor:
    def __init__(self) -> None:
        self.commits = 0

    def commit(self) -> None:
        self.commits += 1


class Env:
    def __init__(self, models: dict[str, Recordset]) -> None:
        self.models = models
        self.cr = Cursor()

    def __getitem__(self, model: str) -> Recordset:
        return self.models[model]


def run(name: str, env: Env, params: dict[str, Any]) -> dict[str, Any]:
    namespace: dict[str, Any] = {"env": env, "params": params}
    exec(load_script(name), namespace)
    result: dict[str, Any] = namespace["_result"]
    return result


@pytest.fixture
def modules() -> Recordset:
    return Recordset(
        [Record("sale"), Record("stock", "uninstalled"), Record("hr", "uninstallable")]
    )


def test_install_skips_installed_and_reports_both(modules: Recordset) -> None:
    env = Env({"ir.module.module": modules})
    result = run("module_action", env, {"action": "install", "modules": ["sale", "stock"]})
    assert modules.calls == ["install:stock"]
    assert result["message"] == "stock installed. Already installed: sale."
    assert env.cr.commits == 1


def test_install_nothing_to_do(modules: Recordset) -> None:
    env = Env({"ir.module.module": modules})
    result = run("module_action", env, {"action": "install", "modules": ["sale"]})
    assert modules.calls == []
    assert result["message"].startswith("Nothing to do.")
    assert env.cr.commits == 0


def test_unknown_module_fails_before_any_change(modules: Recordset) -> None:
    env = Env({"ir.module.module": modules})
    with pytest.raises(Exception, match="not found: typo"):
        run("module_action", env, {"action": "install", "modules": ["sale", "typo"]})
    assert modules.calls == []


def test_uninstallable_module_rejected(modules: Recordset) -> None:
    env = Env({"ir.module.module": modules})
    with pytest.raises(Exception, match="Not installable: hr"):
        run("module_action", env, {"action": "install", "modules": ["hr"]})


@pytest.mark.parametrize("action", ["upgrade", "uninstall"])
def test_upgrade_and_uninstall_require_installed(modules: Recordset, action: str) -> None:
    env = Env({"ir.module.module": modules})
    with pytest.raises(Exception, match=f"cannot {action}: stock"):
        run("module_action", env, {"action": action, "modules": ["sale", "stock"]})
    assert modules.calls == []


def test_upgrade_installed(modules: Recordset) -> None:
    env = Env({"ir.module.module": modules})
    result = run("module_action", env, {"action": "upgrade", "modules": ["sale"]})
    assert modules.calls == ["upgrade:sale"]
    assert result["message"] == "sale upgraded."


def test_update_list_reports_counts() -> None:
    env = Env({"ir.module.module": Recordset([])})
    result = run("update_list", env, {})
    assert result["message"] == "Module list updated: 3 updated, 1 added."


def test_cron_off_lists_disabled_ids() -> None:
    crons = Recordset([Record("a", id=4), Record("b", id=9), Record("c", active=False, id=2)])
    env = Env({"ir.cron": crons})
    result = run("cron_off", env, {})
    assert result["message"] == "2 scheduled action(s) disabled. IDs: 4, 9."
    assert not any(r.active for r in crons)


@pytest.mark.parametrize("name", ["db_backup", "db_restore", "db_duplicate", "db_drop"])
def test_db_scripts_respect_list_db(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    odoo = types.ModuleType("odoo")
    service = types.ModuleType("odoo.service")
    tools = types.ModuleType("odoo.tools")
    service.db = types.SimpleNamespace()  # type: ignore[attr-defined]
    tools.config = {"list_db": False}  # type: ignore[attr-defined]
    for mod_name, mod in {"odoo": odoo, "odoo.service": service, "odoo.tools": tools}.items():
        monkeypatch.setitem(sys.modules, mod_name, mod)

    with pytest.raises(Exception, match="list_db = False"):
        exec(load_script(name), {"params": {}})
