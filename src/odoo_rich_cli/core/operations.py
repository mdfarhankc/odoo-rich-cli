import base64
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any, Literal

from odoo_rich_cli.core.context import Context
from odoo_rich_cli.core.project import ProjectError
from odoo_rich_cli.core.runner import (
    ShellResult,
    load_script,
    run_captured,
    run_script,
    tail,
)

ModuleAction = Literal["install", "upgrade", "uninstall"]
ModuleState = Literal["", "installed", "uninstalled"]

PARTIAL_UPDATE_NOTE = (
    "Odoo commits each module as it goes, so modules loaded before this error may already be "
    "changed. Fix the error and run the same command again."
)


def module_action(ctx: Context, action: ModuleAction, modules: Sequence[str]) -> ShellResult:
    names = list(dict.fromkeys(modules))
    if action == "uninstall":
        return run_script(ctx, load_script("module_uninstall"), {"modules": names})
    return _update_modules(ctx, action, names)


def _update_modules(
    ctx: Context, action: Literal["install", "upgrade"], names: list[str]
) -> ShellResult:
    """Install or upgrade with odoo-bin -i/-u, which creates new columns before using them.

    odoo-bin ignores unknown modules, and -u ignores ones that are not installed, while still
    exiting 0. So the names are checked before, and the resulting states after.
    """
    checked = module_states(ctx, names)
    if not checked.success:
        return checked
    states: dict[str, str] = checked.data or {}
    if problem := _update_problem(action, names, states):
        return ShellResult(False, problem)

    skipped = [n for n in names if states[n] == "installed"] if action == "install" else []
    todo = [n for n in names if n not in skipped]
    note = f" Already installed: {', '.join(skipped)}." if skipped else ""
    if not todo:
        return ShellResult(True, f"Nothing to do.{note}")

    flag, done = ("-i", "installed") if action == "install" else ("-u", "upgraded")
    args = [*ctx.backend.config_args(), "-d", ctx.database, flag, ",".join(todo)]
    try:
        code, output = run_captured(ctx, [*args, "--stop-after-init", "--no-http"])
    except ProjectError as e:
        return ShellResult(False, str(e))
    if code != 0:
        return ShellResult(False, f"{tail(output)}\n{PARTIAL_UPDATE_NOTE}")

    after = module_states(ctx, todo)
    if not after.success:
        return after
    unfinished = [
        f"{n} ({(after.data or {}).get(n)})"
        for n in todo
        if (after.data or {}).get(n) != "installed"
    ]
    if unfinished:
        return ShellResult(
            False, f"{tail(output)}\nOdoo finished without completing: {', '.join(unfinished)}."
        )
    return ShellResult(True, f"{', '.join(todo)} {done}.{note}")


def _update_problem(action: str, names: list[str], states: dict[str, str]) -> str:
    if missing := [n for n in names if n not in states]:
        return (
            f"Module(s) not found: {', '.join(missing)}. "
            "Run 'orc module update-list' if they were just added."
        )
    if blocked := [n for n in names if states[n] == "uninstallable"]:
        return f"Not installable: {', '.join(blocked)}."
    if action == "upgrade" and (
        idle := [n for n in names if states[n] in ("uninstalled", "to install")]
    ):
        return f"Not installed, cannot upgrade: {', '.join(idle)}."
    return ""


def module_states(ctx: Context, modules: Sequence[str]) -> ShellResult:
    """State of each known module, read with SQL so it works before a pending upgrade."""
    if not ctx.database:
        return ShellResult(False, "No database specified. Pass -d <database>.")
    params = {"database": ctx.database, "modules": list(modules)}
    return run_script(ctx, load_script("module_states"), params, needs_env=False)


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


def module_outdated(ctx: Context) -> ShellResult:
    if not ctx.database:
        return ShellResult(False, "No database specified. Pass -d <database>.")
    params = {"database": ctx.database}
    return run_script(ctx, load_script("module_outdated"), params, needs_env=False)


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


def exec_file(ctx: Context, source: str, params: Mapping[str, Any] | None = None) -> ShellResult:
    return run_script(ctx, source, params)


# Database operations call odoo.service.db directly and work without a loaded database.


def db_list(ctx: Context) -> ShellResult:
    return run_script(ctx, load_script("db_list"), needs_env=False)


NATIVE_NEUTRALIZE_SINCE = 16


def db_backup(ctx: Context, name: str, dest: Path, *, filestore: bool = True) -> ShellResult:
    backup_format = "zip" if filestore else "dump"
    temp = ctx.backend.temp_path(f".{backup_format}")
    params = {"name": name, "output": temp, "format": backup_format}
    result = run_script(ctx, load_script("db_backup"), params, needs_env=False)
    if not result.success:
        ctx.backend.remove(temp)
        return result
    try:
        ctx.backend.copy_out(temp, dest)
    except (OSError, ProjectError) as e:
        return ShellResult(False, f"Backup created but could not be saved to {dest}: {e}")
    return ShellResult(True, f"Database '{name}' backed up to {dest}.")


def db_restore(
    ctx: Context, name: str, source: Path, *, copy: bool, neutralize: bool = False
) -> ShellResult:
    """Restore `source` as `name`; with neutralize, make the copy safe (native on 16+)."""
    native = neutralize and (ctx.backend.odoo_version() or 0) >= NATIVE_NEUTRALIZE_SINCE
    try:
        path = ctx.backend.copy_in(source)
    except ProjectError as e:
        return ShellResult(False, str(e))
    try:
        params = {"name": name, "input": path, "copy": copy, "neutralize": native}
        result = run_script(ctx, load_script("db_restore"), params, needs_env=False)
    finally:
        ctx.backend.remove(path)
    if not result.success:
        return result

    message = f"Database '{name}' restored from {source}."
    if native:
        return ShellResult(True, f"{message} Neutralized.")
    if neutralize:
        legacy = run_script(replace(ctx, database=name), load_script("neutralize_legacy"))
        if not legacy.success:
            return ShellResult(False, f"{message} Neutralizing failed: {legacy.message}")
        return ShellResult(True, f"{message} Neutralized: {legacy.message}")
    return ShellResult(True, message)


def db_duplicate(ctx: Context, source: str, target: str) -> ShellResult:
    params = {"source": source, "target": target}
    return run_script(ctx, load_script("db_duplicate"), params, needs_env=False)


def db_drop(ctx: Context, name: str) -> ShellResult:
    return run_script(ctx, load_script("db_drop"), {"name": name}, needs_env=False)
