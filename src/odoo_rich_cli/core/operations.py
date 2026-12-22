import base64
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Literal

from odoo_rich_cli.core.context import Context
from odoo_rich_cli.core.project import ProjectError
from odoo_rich_cli.core.runner import ShellResult, load_script, run_script

ModuleAction = Literal["install", "upgrade", "uninstall"]
ModuleState = Literal["", "installed", "uninstalled"]


def module_action(ctx: Context, action: ModuleAction, modules: Sequence[str]) -> ShellResult:
    unique = list(dict.fromkeys(modules))
    return run_script(ctx, load_script("module_action"), {"action": action, "modules": unique})


def module_states(ctx: Context, modules: Sequence[str]) -> ShellResult:
    return run_script(ctx, load_script("module_states"), {"modules": list(modules)})


def i18n_check(
    ctx: Context, modules: Sequence[str], langs: Sequence[str], *, require_active: bool
) -> ShellResult:
    params = {"modules": list(modules), "langs": list(langs), "require_active": require_active}
    return run_script(ctx, load_script("i18n_check"), params)


def i18n_import(
    ctx: Context, content: bytes, file_format: str, lang: str, *, overwrite: bool
) -> ShellResult:
    params = {
        "content": base64.b64encode(content).decode("ascii"),
        "format": file_format,
        "lang": lang,
        "overwrite": overwrite,
    }
    return run_script(ctx, load_script("i18n_import"), params)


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


def db_backup(ctx: Context, name: str, dest: Path) -> ShellResult:
    temp = ctx.backend.temp_path(".zip")
    result = run_script(
        ctx, load_script("db_backup"), {"name": name, "output": temp}, needs_env=False
    )
    if not result.success:
        ctx.backend.remove(temp)
        return result
    try:
        ctx.backend.copy_out(temp, dest)
    except (OSError, ProjectError) as e:
        return ShellResult(False, f"Backup created but could not be saved to {dest}: {e}")
    return ShellResult(True, f"Database '{name}' backed up to {dest}.")


def db_restore(ctx: Context, name: str, source: Path, *, copy: bool) -> ShellResult:
    try:
        path = ctx.backend.copy_in(source)
    except ProjectError as e:
        return ShellResult(False, str(e))
    try:
        params = {"name": name, "input": path, "copy": copy}
        result = run_script(ctx, load_script("db_restore"), params, needs_env=False)
    finally:
        ctx.backend.remove(path)
    return (
        replace(result, message=f"Database '{name}' restored from {source}.")
        if result.success
        else result
    )


def db_duplicate(ctx: Context, source: str, target: str) -> ShellResult:
    params = {"source": source, "target": target}
    return run_script(ctx, load_script("db_duplicate"), params, needs_env=False)


def db_drop(ctx: Context, name: str) -> ShellResult:
    return run_script(ctx, load_script("db_drop"), {"name": name}, needs_env=False)
