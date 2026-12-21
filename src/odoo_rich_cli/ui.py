import io
import sys
from typing import Any, NoReturn

import typer
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.rule import Rule
from rich.status import Status
from rich.table import Table
from rich.text import Text

from odoo_rich_cli.core.runner import ShellResult


def _replace_unencodable_output() -> None:
    # Redirected output on Windows uses the ANSI code page (e.g. cp1252); Odoo data such as
    # Arabic names would otherwise raise UnicodeEncodeError instead of printing.
    for stream in (sys.stdout, sys.stderr):
        if (
            isinstance(stream, io.TextIOWrapper)
            and stream.encoding.lower().replace("-", "") != "utf8"
        ):
            stream.reconfigure(errors="replace")


_replace_unencodable_output()
console = Console()

STATE_COLORS = {
    "installed": "green",
    "uninstalled": "dim",
    "to upgrade": "yellow",
    "to install": "cyan",
    "to remove": "red",
}


def _panel(message: str, title: str, color: str) -> None:
    console.print(
        Panel(f"[{color}]{message}[/]", title=f"[bold {color}]{title}[/]", border_style=color)
    )


def show_success(message: str, title: str = "Success") -> None:
    """`message` is Rich markup; escape untrusted text before passing it."""
    _panel(message, title, "green")


def show_failure(message: str, title: str = "Failed") -> None:
    _panel(message, title, "red")


def show_warning(message: str, title: str = "Result") -> None:
    _panel(message, title, "yellow")


def exit_with_error(message: str, code: int = 1) -> NoReturn:
    show_failure(escape(message), title="Error")
    raise typer.Exit(code)


def show_result(result: ShellResult, *, show_traceback: bool = False) -> None:
    if result.success:
        show_success(escape(result.message))
        return
    show_failure(escape(result.message))
    if show_traceback and result.traceback:
        console.print(Text(result.traceback.rstrip(), style="dim"))


def _text(value: Any, style: str = "") -> Text:
    return Text("" if value is None else str(value), style=style)


def _state(state: str) -> Text:
    return _text(state, STATE_COLORS.get(state, "white"))


def _names(names: list[str]) -> Text:
    return _text(", ".join(names)) if names else _text("none", "dim")


def render_module_info(data: dict[str, Any]) -> None:
    table = Table(show_header=False, box=None, padding=(0, 2))
    table.add_column(style="bold", width=16)
    table.add_column()

    table.add_row("Name", _text(data.get("name")))
    table.add_row("Technical Name", _text(data.get("technical_name")))
    table.add_row("State", _state(data.get("state", "")))
    table.add_row("Version", _text(data.get("version")))
    table.add_row("Author", _text(data.get("author")))
    table.add_row("Summary", _text(data.get("summary")))
    table.add_row("Dependencies", _names(data.get("dependencies", [])))
    table.add_row("Dependents", _names(data.get("reverse_dependencies", [])))

    console.print(
        Panel(table, title="[bold]Module Info[/]", border_style="bright_blue", padding=(1, 2))
    )


def render_module_list(data: list[dict[str, Any]], message: str) -> None:
    if not data:
        show_warning(escape(message))
        return

    table = Table(title=_text(message), border_style="bright_blue", header_style="bold")
    table.add_column("#", style="dim", width=5, justify="right")
    table.add_column("Technical Name", style="bold")
    table.add_column("Name")
    table.add_column("State")
    table.add_column("Version", style="dim")

    for i, m in enumerate(data, 1):
        table.add_row(
            str(i),
            _text(m.get("technical_name")),
            _text(m.get("name")),
            _state(m.get("state", "")),
            _text(m.get("version")),
        )

    console.print(table)


def render_cron_list(data: list[dict[str, Any]], message: str) -> None:
    if not data:
        show_warning(escape(message))
        return

    table = Table(title=_text(message), border_style="bright_blue", header_style="bold")
    table.add_column("ID", style="dim", width=6, justify="right")
    table.add_column("Name", style="bold")
    table.add_column("Active")
    table.add_column("Interval", style="dim")
    table.add_column("Model", style="dim")

    for c in data:
        table.add_row(
            _text(c.get("id")),
            _text(c.get("name")),
            _text("ON", "green") if c.get("active") else _text("OFF", "red"),
            _text(f"{c.get('interval_number', '')} {c.get('interval_type', '')}"),
            _text(c.get("model")),
        )

    console.print(table)
    console.print()
    console.print("[dim]  Use [bold]orc cron toggle <ID>[/] to toggle a specific cron.[/]")


def render_db_list(data: list[str], message: str) -> None:
    if not data:
        show_warning(escape(message))
        return

    table = Table(title=_text(message), border_style="bright_blue", header_style="bold")
    table.add_column("#", style="dim", width=5, justify="right")
    table.add_column("Database", style="bold")

    for i, name in enumerate(data, 1):
        table.add_row(str(i), _text(name))

    console.print(table)


def render_checks(rows: list[tuple[str, bool | None, str]]) -> None:
    """Rows of (check, passed, detail). passed=None renders as a warning."""
    table = Table(show_header=False, box=None, padding=(0, 2))
    table.add_column(width=6)
    table.add_column(style="bold", no_wrap=True)
    table.add_column(overflow="fold")

    marks = {True: _text("OK", "green"), False: _text("FAIL", "red"), None: _text("WARN", "yellow")}
    for name, passed, detail in rows:
        table.add_row(marks[passed], _text(name), _text(detail))

    console.print(Panel(table, title="[bold]orc doctor[/]", border_style="bright_blue"))


def rule(title: str = "") -> None:
    # Panels fall back to ASCII on non-UTF-8 consoles (e.g. cp1252), but Rule does not.
    characters = "\u2500" if console.encoding.lower().startswith("utf") else "-"
    console.print(Rule(title, style="dim", characters=characters))


def status(label: str, db_name: str, target: str = "") -> Status:
    db = escape(db_name or "(no database)")
    if target:
        text = f"  [bold cyan]{label}[/] [yellow]{escape(target)}[/] on [bold]{db}[/]..."
    else:
        text = f"  [bold cyan]{label}[/] on [bold]{db}[/]..."
    return console.status(text, spinner="dots")
