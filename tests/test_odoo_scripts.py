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

    def with_context(self, **_: Any) -> "Recordset":
        return self

    def __sub__(self, other: "Recordset") -> "Recordset":
        return Recordset([r for r in self.records if r not in other.records], self.calls)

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


class NeutralEnv(Env):
    def __init__(self, models: dict[str, Recordset], autovacuum: Record | None) -> None:
        super().__init__(models)
        self.autovacuum = autovacuum
        self.created: list[dict[str, Any]] = []

    def __contains__(self, model: str) -> bool:
        return model in self.models

    def ref(self, xmlid: str, raise_if_not_found: bool = True) -> Recordset | None:
        assert xmlid == "base.autovacuum_job"
        return Recordset([self.autovacuum]) if self.autovacuum else None


def test_legacy_neutralize_mirrors_odoo_16_rules() -> None:
    vacuum = Record("autovacuum", id=1)
    crons = Recordset([vacuum, Record("send invoices", id=2), Record("off", active=False, id=3)])
    servers = Recordset([Record("smtp")])
    env = NeutralEnv({"ir.cron": crons, "ir.mail_server": servers}, vacuum)

    class Server(Recordset):
        def create(self, values: dict[str, Any]) -> None:
            env.created.append(values)

    env.models["ir.mail_server"] = Server(servers.records)
    result = run("neutralize_legacy", env, {})

    assert not servers.records[0].active
    assert env.created[0]["smtp_host"] == "invalid"
    assert vacuum.active is True
    assert crons.records[1].active is False
    assert "1 cron(s) disabled" in result["message"]
    assert "payment" not in result["message"]  # model not installed: skipped
    assert env.cr.commits == 1


def test_uninstall(modules: Recordset) -> None:
    env = Env({"ir.module.module": modules})
    assert run("module_uninstall", env, {"modules": ["sale"]})["message"] == "sale uninstalled."
    assert modules.calls == ["uninstall:sale"]
    for name, error in (("typo", "not found: typo"), ("stock", "cannot uninstall: stock")):
        with pytest.raises(Exception, match=error):
            run("module_uninstall", env, {"modules": [name]})


@pytest.mark.parametrize("class_name", ["Module", "IrModuleModule"])  # renamed in 19.0
def test_outdated_lists_only_newer_on_disk(
    monkeypatch: pytest.MonkeyPatch, class_name: str
) -> None:
    on_disk = {"sale": "14.0.1.2", "stock": "14.0.1.1", "older": "14.0.1.0"}
    in_db = [("sale", "14.0.1.1"), ("stock", "14.0.1.1"), ("older", "14.0.2.0"), ("gone", "1.0")]

    class Model:
        @classmethod
        def get_module_info(cls, name: str) -> dict[str, str]:
            return {"version": on_disk[name]} if name in on_disk else {}

    cursor = types.SimpleNamespace(
        execute=lambda query: None, fetchall=lambda: in_db, close=lambda: None
    )
    fakes: dict[str, dict[str, Any]] = {
        "odoo": {},
        "odoo.sql_db": {"db_connect": lambda name: types.SimpleNamespace(cursor=lambda: cursor)},
        "odoo.addons": {},
        "odoo.addons.base": {},
        "odoo.addons.base.models": {},
        "odoo.addons.base.models.ir_module": {class_name: Model},
        "odoo.tools": {},
        "odoo.tools.parse_version": {
            "parse_version": lambda v: tuple(int(x) for x in v.split("."))
        },
    }
    for name, attrs in fakes.items():
        module = types.ModuleType(name)
        module.__dict__.update(attrs)
        monkeypatch.setitem(sys.modules, name, module)
        parent, _, child = name.rpartition(".")
        if parent:
            setattr(sys.modules[parent], child, module)

    namespace: dict[str, Any] = {"params": {"database": "db"}}
    exec(load_script("module_outdated"), namespace)
    assert namespace["_result"]["data"] == [
        {"name": "sale", "installed": "14.0.1.1", "available": "14.0.1.2"}
    ]
