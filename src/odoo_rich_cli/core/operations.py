"""One function per Odoo operation. Each returns a ShellResult; none of them prints."""

import base64
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any, Literal

from odoo_rich_cli.core.context import Context
from odoo_rich_cli.core.process import tail
from odoo_rich_cli.core.project import ProjectError
from odoo_rich_cli.core.runner import ShellResult, capture_odoo, load_script, run_script

ModuleAction = Literal["install", "upgrade", "uninstall"]
ModuleState = Literal["", "installed", "uninstalled"]

NEUTRALIZE_SINCE = 16
PARTIAL_UPDATE_NOTE = (
    "Odoo commits each module as it goes, so modules loaded before this error may already be "
    "changed. Fix the error and run the same command again."
)


def _run(ctx: Context, script: str, **params: Any) -> ShellResult:
    return run_script(ctx, load_script(script), params)


def _run_without_registry(ctx: Context, script: str, **params: Any) -> ShellResult:
    """For scripts that use SQL or odoo.service.db, which work before a pending upgrade."""
    return run_script(ctx, load_script(script), params, needs_env=False)


def _manage_database(ctx: Context, script: str, **params: Any) -> ShellResult:
    """For scripts that change databases: refused when the Odoo config has list_db = False."""
    payload = load_script("db_management_allowed") + load_script(script)
    return run_script(ctx, payload, params, needs_env=False)


# Modules


def module_action(ctx: Context, action: ModuleAction, modules: Sequence[str]) -> ShellResult:
    names = list(dict.fromkeys(modules))
    if action == "uninstall":
        return _run(ctx, "module_uninstall", modules=names)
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
        output = capture_odoo(ctx, [*args, "--stop-after-init", "--no-http"])
    except ProjectError as e:
        return ShellResult(False, str(e))
    if not output.ok:
        return ShellResult(False, f"{tail(output.text)}\n{PARTIAL_UPDATE_NOTE}")

    after = module_states(ctx, todo)
    if not after.success:
        return after
    new_states: dict[str, str] = after.data or {}
    unfinished = [f"{n} ({new_states.get(n)})" for n in todo if new_states.get(n) != "installed"]
    if unfinished:
        problem = f"Odoo finished without completing: {', '.join(unfinished)}."
        return ShellResult(False, f"{tail(output.text)}\n{problem}")
    return ShellResult(True, f"{', '.join(todo)} {done}.{note}")


def _update_problem(action: str, names: list[str], states: dict[str, str]) -> str:
    if missing := [n for n in names if n not in states]:
        return modules_not_found(missing)
    if blocked := [n for n in names if states[n] == "uninstallable"]:
        return f"Not installable: {', '.join(blocked)}."
    if action == "upgrade" and (
        idle := [n for n in names if states[n] in ("uninstalled", "to install")]
    ):
        return f"Not installed, cannot upgrade: {', '.join(idle)}."
    return ""


def modules_not_found(names: Sequence[str]) -> str:
    return (
        f"Module(s) not found: {', '.join(names)}. "
        "Run 'orc module update-list' if they were just added."
    )


def module_states(ctx: Context, modules: Sequence[str]) -> ShellResult:
    """State of each known module."""
    return _query_modules(ctx, "module_states", modules=list(modules))


def module_outdated(ctx: Context) -> ShellResult:
    """Installed modules whose version on disk is newer."""
    return _query_modules(ctx, "module_outdated")


def _query_modules(ctx: Context, script: str, **params: Any) -> ShellResult:
    if not ctx.database:
        return ShellResult(False, "No database specified. Pass -d <database>.")
    return _run_without_registry(ctx, script, database=ctx.database, **params)


def module_info(ctx: Context, module: str) -> ShellResult:
    return _run(ctx, "module_info", module=module)


def module_list(ctx: Context, state: ModuleState = "") -> ShellResult:
    return _run(ctx, "module_list", state=state)


def update_list(ctx: Context) -> ShellResult:
    return _run(ctx, "update_list")


# Databases


def db_list(ctx: Context) -> ShellResult:
    return _run_without_registry(ctx, "db_list")


def db_backup(ctx: Context, name: str, dest: Path, *, filestore: bool = True) -> ShellResult:
    backup_format = "zip" if filestore else "dump"
    temp = ctx.backend.temp_path(f".{backup_format}")
    result = _manage_database(ctx, "db_backup", name=name, output=temp, format=backup_format)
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
    native = neutralize and (ctx.backend.odoo_version() or 0) >= NEUTRALIZE_SINCE
    try:
        path = ctx.backend.copy_in(source)
    except ProjectError as e:
        return ShellResult(False, str(e))
    try:
        result = _manage_database(
            ctx, "db_restore", name=name, input=path, copy=copy, neutralize=native
        )
    finally:
        ctx.backend.remove(path)
    if not result.success:
        return result

    message = f"Database '{name}' restored from {source}."
    if native:
        return ShellResult(True, f"{message} Neutralized.")
    if neutralize:
        legacy = _run(replace(ctx, database=name), "neutralize_legacy")
        if not legacy.success:
            return ShellResult(False, f"{message} Neutralizing failed: {legacy.message}")
        return ShellResult(True, f"{message} Neutralized: {legacy.message}")
    return ShellResult(True, message)


def db_duplicate(ctx: Context, source: str, target: str) -> ShellResult:
    return _manage_database(ctx, "db_duplicate", source=source, target=target)


def db_drop(ctx: Context, name: str) -> ShellResult:
    return _manage_database(ctx, "db_drop", name=name)


# Scheduled actions, users, assets, scripts


def cron_list(ctx: Context) -> ShellResult:
    return _run(ctx, "cron_list")


def cron_toggle(ctx: Context, cron_id: int) -> ShellResult:
    return _run(ctx, "cron_toggle", id=cron_id)


def cron_off(ctx: Context) -> ShellResult:
    return _run(ctx, "cron_off")


def reset_password(ctx: Context, login: str, password: str) -> ShellResult:
    return _run(ctx, "reset_password", login=login, password=password)


def assets_clear(ctx: Context) -> ShellResult:
    return _run(ctx, "assets_clear")


def exec_file(ctx: Context, source: str, params: Mapping[str, Any] | None = None) -> ShellResult:
    return run_script(ctx, source, params)


# Translations


def i18n_check(
    ctx: Context, modules: Sequence[str], langs: Sequence[str], *, require_active: bool
) -> ShellResult:
    return _run(
        ctx, "i18n_check", modules=list(modules), langs=list(langs), require_active=require_active
    )


def i18n_import(
    ctx: Context, content: bytes, file_format: str, lang: str, *, overwrite: bool
) -> ShellResult:
    encoded = base64.b64encode(content).decode("ascii")
    return _run(
        ctx, "i18n_import", content=encoded, format=file_format, lang=lang, overwrite=overwrite
    )
