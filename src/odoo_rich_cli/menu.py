"""Interactive menu: prompts for arguments, then runs the same CLI commands."""

from collections.abc import Callable
from dataclasses import dataclass

import typer
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from odoo_rich_cli import __version__, ui
from odoo_rich_cli.core.context import resolve_context
from odoo_rich_cli.core.project import ProjectError
from odoo_rich_cli.ui import console

BANNER = r"""
   ____
  / __ \_________
 / / / / ___/ __/
/ /_/ / /  / /__
\____/_/   \___/
"""

# Returns the CLI arguments to run, or None when the user cancelled.
Builder = Callable[[], list[str] | None]


@dataclass(frozen=True)
class Item:
    name: str
    description: str
    build: Builder


@dataclass(frozen=True)
class Section:
    """A submenu of items, or a single command when `command` is set."""

    name: str
    description: str
    items: tuple[Item, ...] = ()
    command: tuple[str, ...] = ()


def _ask(label: str, default: str = "", hint: str = "") -> str:
    """Returns the answer, or `default` on Enter. `hint` describes what Enter does."""
    shown = hint or default
    suffix = f" [dim](Enter for {escape(shown)})[/]" if shown else ""
    return console.input(f"  [bold]{escape(label)}[/]{suffix}: ").strip() or default


def _ask_required(label: str) -> str | None:
    value = _ask(label)
    if not value:
        console.print(f"  [red]{label} is required.[/]")
        return None
    return value


def _ask_names(label: str) -> list[str] | None:
    value = _ask_required(f"{label} (space or comma separated)")
    return value.replace(",", " ").split() if value else None


def _with(prefix: list[str], value: str | list[str] | None) -> list[str] | None:
    if value is None:
        return None
    return [*prefix, *([value] if isinstance(value, str) else value)]


def _fixed(*args: str) -> Builder:
    return lambda: list(args)


def _module_list() -> list[str]:
    choice = _ask("Filter: (1) All  (2) Installed  (3) Uninstalled", "1")
    return ["module", "list", *{"2": ["--installed"], "3": ["--uninstalled"]}.get(choice, [])]


def _db_backup() -> list[str] | None:
    name = _ask_required("Database name")
    if name is None:
        return None
    output = _ask("Output file", hint="./<name>-<timestamp>.zip")
    return ["db", "backup", name, *(["-o", output] if output else [])]


def _db_restore() -> list[str] | None:
    name = _ask_required("New database name")
    file = _ask_required("Backup file") if name else None
    if name is None or file is None:
        return None
    copy = _ask("Restore as a copy? (y/N)", "n").lower().startswith("y")
    return ["db", "restore", name, file, *(["--copy"] if copy else [])]


def _db_duplicate() -> list[str] | None:
    source = _ask_required("Source database")
    target = _ask_required("New database name") if source else None
    if source is None or target is None:
        return None
    return ["db", "duplicate", source, target]


def _db_drop() -> list[str] | None:
    name = _ask_required("Database to drop")
    if name is None:
        return None
    if _ask(f"Type '{name}' to confirm") != name:
        console.print("  [yellow]Cancelled.[/]")
        return None
    return ["db", "drop", name, "--yes"]


def _test() -> list[str] | None:
    modules = _ask_names("Modules to test")
    if modules is None:
        return None
    tags = _ask("Test tags", hint="none")
    return ["test", *modules, *(["--tags", tags] if tags else [])]


def _scaffold() -> list[str] | None:
    name = _ask_required("Module name")
    if name is None:
        return None
    return ["scaffold", name, "--path", _ask("Parent directory", ".")]


SECTIONS: tuple[Section, ...] = (
    Section("Run server", "Start Odoo", command=("run",)),
    Section("Odoo shell", "Interactive shell on the database", command=("shell",)),
    Section("Modules", "Install, upgrade, inspect", (
        Item("Install", "Install modules", lambda: _with(["module", "install"], _ask_names("Modules"))),
        Item("Upgrade", "Upgrade modules", lambda: _with(["module", "upgrade"], _ask_names("Modules"))),
        Item("Uninstall", "Uninstall modules", lambda: _with(["module", "uninstall"], _ask_names("Modules"))),
        Item("Info", "Details about a module", lambda: _with(["module", "info"], _ask_required("Module"))),
        Item("List", "List modules by state", _module_list),
        Item("Update list", "Refresh the module list", _fixed("module", "update-list")),
    )),
    Section("Databases", "List, back up, restore, drop", (
        Item("List", "Databases on the server", _fixed("db", "list")),
        Item("Backup", "Back up to a zip", _db_backup),
        Item("Restore", "Restore from a zip", _db_restore),
        Item("Duplicate", "Copy a database", _db_duplicate),
        Item("Drop", "Delete a database", _db_drop),
    )),
    Section("Scheduled actions", "List and switch crons", (
        Item("List", "All scheduled actions", _fixed("cron", "list")),
        Item("Toggle", "Switch one on or off", lambda: _with(["cron", "toggle"], _ask_required("Cron ID"))),
        Item("Disable all", "Turn every cron off", _fixed("cron", "off")),
    )),
    Section("Maintenance", "Assets and passwords", (
        Item("Clear assets", "Delete compiled CSS/JS bundles", _fixed("assets", "clear")),
        Item("Reset password", "Set a user's password", lambda: ["user", "reset-password", "-u", _ask("User login", "admin")]),
    )),
    Section("Development", "Tests, scripts, code quality", (
        Item("Run tests", "Test modules", _test),
        Item("Run script", "Execute a .py file in odoo shell", lambda: _with(["exec"], _ask_required("Script path"))),
        Item("Scaffold", "Create a module skeleton", _scaffold),
        Item("Format", "ruff format custom addons", _fixed("fmt")),
        Item("Lint", "pylint-odoo on custom addons", _fixed("lint")),
        Item("Doctor", "Check the environment", _fixed("doctor")),
    )),
)  # fmt: skip


def _invoke(args: list[str], global_args: list[str]) -> None:
    from odoo_rich_cli.cli import app

    command = typer.main.get_command(app)
    try:
        command.main(args=[*global_args, *args], prog_name="orc", standalone_mode=False)
    except typer.Abort:
        console.print("  [yellow]Cancelled.[/]")
    except typer.TyperException as e:
        # Usage errors (bad or missing arguments); the CLI would print these and exit.
        show = getattr(e, "show", None)
        if callable(show):
            show()
        else:
            console.print(f"  [red]{escape(str(e))}[/]")


def _menu(title: str, rows: list[tuple[str, str]], back_label: str) -> str:
    table = Table(show_header=False, box=None, padding=(0, 2))
    table.add_column(style="bold cyan", width=4, justify="right")
    table.add_column(style="bold white", width=20)
    table.add_column(style="dim")
    for i, (name, description) in enumerate(rows, 1):
        table.add_row(str(i), Text(name), Text(description))
    table.add_row("")
    table.add_row("0", back_label, "")

    console.print()
    console.print(Panel(table, title=f"[bold]{escape(title)}[/]", border_style="bright_blue"))
    return console.input("  [bold bright_blue]>[/] ").strip()


def _pick(choice: str, count: int) -> int | None:
    return int(choice) - 1 if choice.isdigit() and 1 <= int(choice) <= count else None


def _show_header(config: str | None, database: str | None) -> str | None:
    console.print(
        Panel(
            Text(BANNER, style="bold purple"),
            subtitle=f"[dim]v{__version__}[/]",
            border_style="bright_blue",
        )
    )
    try:
        ctx = resolve_context(config, database, need_db=False)
    except ProjectError as e:
        console.print(
            Panel(
                Text(str(e), style="yellow"), title="[bold yellow]Setup[/]", border_style="yellow"
            )
        )
        return database

    if not ctx.database:
        database = _ask("No database configured. Database to use", hint="none") or None

    table = Table(show_header=False, box=None, padding=(0, 1))
    table.add_column(style="dim", width=10)
    table.add_column(style="bold")
    table.add_row("Project", Text(str(ctx.project.root)))
    table.add_row("Config", Text(str(ctx.conf.path)))
    table.add_row("Database", Text(database or ctx.database or "(none)"))
    table.add_row("Python", Text(f"{ctx.python.path} ({ctx.python.source})"))
    console.print(Panel(table, title="[bold green]Project[/]", border_style="green"))
    return database


def _run_section(section: Section, global_args: list[str]) -> None:
    while True:
        choice = _menu(section.name, [(i.name, i.description) for i in section.items], "Back")
        if choice == "0":
            return
        index = _pick(choice, len(section.items))
        if index is None:
            console.print("  [red]Invalid choice.[/]")
            continue
        ui.rule()
        args = section.items[index].build()
        if args is not None:
            _invoke(args, global_args)


def interactive_menu(config: str | None = None, database: str | None = None) -> None:
    console.clear()
    database = _show_header(config, database)
    global_args = [*(["-c", config] if config else []), *(["-d", database] if database else [])]

    while True:
        choice = _menu("Operations", [(s.name, s.description) for s in SECTIONS], "Exit")
        if choice == "0":
            ui.rule("Goodbye")
            return
        index = _pick(choice, len(SECTIONS))
        if index is None:
            console.print("  [red]Invalid choice.[/]")
            continue
        section = SECTIONS[index]
        if section.command:
            _invoke(list(section.command), global_args)
        else:
            _run_section(section, global_args)
