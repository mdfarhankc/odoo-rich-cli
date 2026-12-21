from collections.abc import Sequence
from typing import Literal

from odoo_rich_cli.core.context import Context
from odoo_rich_cli.core.runner import ShellResult, load_script, run_script

ModuleAction = Literal["install", "upgrade", "uninstall"]
ModuleState = Literal["", "installed", "uninstalled"]


def module_action(ctx: Context, action: ModuleAction, modules: Sequence[str]) -> ShellResult:
    unique = list(dict.fromkeys(modules))
    return run_script(ctx, load_script("module_action"), {"action": action, "modules": unique})


def module_states(ctx: Context, modules: Sequence[str]) -> ShellResult:
    return run_script(ctx, load_script("module_states"), {"modules": list(modules)})


def module_info(ctx: Context, module: str) -> ShellResult:
    return run_script(ctx, load_script("module_info"), {"module": module})


def module_list(ctx: Context, state: ModuleState = "") -> ShellResult:
    return run_script(ctx, load_script("module_list"), {"state": state})


def update_list(ctx: Context) -> ShellResult:
    return run_script(ctx, load_script("update_list"))


def assets_clear(ctx: Context) -> ShellResult:
    return run_script(ctx, load_script("assets_clear"))


def reset_password(ctx: Context, login: str, password: str) -> ShellResult:
    return run_script(ctx, load_script("reset_password"), {"login": login, "password": password})


def cron_list(ctx: Context) -> ShellResult:
    return run_script(ctx, load_script("cron_list"))


def cron_toggle(ctx: Context, cron_id: int) -> ShellResult:
    return run_script(ctx, load_script("cron_toggle"), {"id": cron_id})


def cron_off(ctx: Context) -> ShellResult:
    return run_script(ctx, load_script("cron_off"))


def exec_file(ctx: Context, source: str) -> ShellResult:
    return run_script(ctx, source)


# Database operations call odoo.service.db directly and work without a loaded database.


def db_list(ctx: Context) -> ShellResult:
    return run_script(ctx, load_script("db_list"), needs_env=False)


def db_backup(ctx: Context, name: str, output: str) -> ShellResult:
    return run_script(
        ctx, load_script("db_backup"), {"name": name, "output": output}, needs_env=False
    )


def db_restore(ctx: Context, name: str, source: str, *, copy: bool) -> ShellResult:
    params = {"name": name, "input": source, "copy": copy}
    return run_script(ctx, load_script("db_restore"), params, needs_env=False)


def db_duplicate(ctx: Context, source: str, target: str) -> ShellResult:
    params = {"source": source, "target": target}
    return run_script(ctx, load_script("db_duplicate"), params, needs_env=False)


def db_drop(ctx: Context, name: str) -> ShellResult:
    return run_script(ctx, load_script("db_drop"), {"name": name}, needs_env=False)
