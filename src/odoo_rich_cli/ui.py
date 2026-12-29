import io
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, NoReturn

import typer
from rich.console import Console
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
# soft_wrap: never break message lines ourselves, so commands in them stay copy-pasteable.
console = Console(highlight=False, soft_wrap=True)
err_console = Console(stderr=True, highlight=False, soft_wrap=True)

STATE_COLORS = {
    "installed": "green",
    "uninstalled": "dim",
    "to upgrade": "yellow",
    "to install": "cyan",
    "to remove": "red",
}


def print_json(data: Any) -> None:
    """Machine-readable output: UTF-8 JSON on stdout, nothing else."""
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    # JSON is UTF-8 by definition; bypass the console code page so names are never lost.
    buffer = getattr(sys.stdout, "buffer", None)
    if buffer is None:
        sys.stdout.write(text)
        return
    sys.stdout.flush()
    buffer.write(text.encode("utf-8"))
    buffer.flush()


def show_success(message: str) -> None:
    console.print(Text(message))


def show_failure(message: str) -> None:
    err_console.print(Text.assemble(("Error: ", "bold red"), message))


def show_note(message: str) -> None:
    err_console.print(Text(message, style="dim"))


def show_created(path: Path) -> None:
    console.print(Text.assemble(("Created ", "green"), str(path)))


def show_skipped(path: Path) -> None:
    console.print(Text.assemble(("Skipped ", "yellow"), f"{path} (already exists)"))


def show_warning(message: str) -> None:
    err_console.print(Text.assemble(("Warning: ", "yellow"), message))


def exit_with_error(message: str, code: int = 1) -> NoReturn:
    show_failure(message)
    raise typer.Exit(code)


def show_result(result: ShellResult, *, show_traceback: bool = False) -> None:
    if result.success:
        show_success(result.message)
        return
    if show_traceback and result.traceback:
        err_console.print(Text(result.traceback.rstrip(), style="dim"))
    show_failure(result.message)


def _text(value: Any, style: str = "") -> Text:
    return Text("" if value is None else str(value), style=style)


def _state(state: str) -> Text:
    return _text(state, STATE_COLORS.get(state, ""))


def _table(*headers: str, show_header: bool = True) -> Table:
    table = Table(box=None, show_header=show_header, header_style="bold", pad_edge=False)
    for header in headers:
        table.add_column(header)
    return table


def _summary(message: str) -> None:
    console.print(Text(message, style="dim"))


def render_module_info(data: dict[str, Any], _message: str) -> None:
    table = _table("", "", show_header=False)
    table.columns[0].style = "bold"

    def names(values: list[str]) -> Text:
        return _text(", ".join(values)) if values else _text("none", "dim")

    table.add_row("Name", _text(data.get("name")))
    table.add_row("Technical name", _text(data.get("technical_name")))
    table.add_row("State", _state(data.get("state", "")))
    table.add_row("Version", _text(data.get("version")))
    table.add_row("Author", _text(data.get("author")))
    table.add_row("Summary", _text(data.get("summary")))
    table.add_row("Dependencies", names(data.get("dependencies", [])))
    table.add_row("Dependents", names(data.get("reverse_dependencies", [])))
    console.print(table)


def render_module_list(data: list[dict[str, Any]], message: str) -> None:
    if data:
        table = _table("Technical name", "Name", "State", "Version")
        for m in data:
            table.add_row(
                _text(m.get("technical_name")),
                _text(m.get("name")),
                _state(m.get("state", "")),
                _text(m.get("version")),
            )
        console.print(table)
    _summary(message)


def render_outdated(data: list[dict[str, Any]], message: str) -> None:
    if data:
        table = _table("Module", "Installed", "On disk")
        for row in data:
            table.add_row(
                _text(row.get("name")),
                _text(row.get("installed")),
                _text(row.get("available"), "green"),
            )
        console.print(table)
        _summary(f"{message} Upgrade them with: orc module upgrade --outdated")
        return
    _summary("All installed modules are up to date.")


def render_cron_list(data: list[dict[str, Any]], message: str) -> None:
    if data:
        table = _table("ID", "Active", "Interval", "Model", "Name")
        table.columns[0].justify = "right"
        for c in data:
            table.add_row(
                _text(c.get("id")),
                _text("on", "green") if c.get("active") else _text("off", "red"),
                _text(f"{c.get('interval_number', '')} {c.get('interval_type', '')}"),
                _text(c.get("model")),
                _text(c.get("name")),
            )
        console.print(table)
    _summary(f"{message} Toggle one with: orc cron toggle <ID>")


def render_db_list(data: list[str], message: str) -> None:
    for name in data:
        console.print(_text(name))
    _summary(message)


def render_checks(rows: Sequence[tuple[str, bool | None, str]]) -> None:
    """Rows of (check, passed, detail). passed=None renders as a warning."""
    marks = {
        True: _text("ok", "green"),
        False: _text("FAIL", "bold red"),
        None: _text("warn", "yellow"),
    }
    table = _table("", "", "", show_header=False)
    table.columns[1].no_wrap = True
    table.columns[2].overflow = "fold"
    for name, passed, detail in rows:
        table.add_row(marks[passed], _text(name), _text(detail))
    console.print(table)


def status(label: str, db_name: str, target: str = "") -> Status:
    """Transient spinner; Rich disables it when output is not a terminal."""
    text = Text.assemble(label, " ")
    if target:
        text.append(target, style="bold")
        text.append(" ")
    text.append(f"on {db_name or '(no database)'}...", style="dim")
    # On stderr, so stdout carries only results (and stays clean JSON with --json).
    return err_console.status(text, spinner="dots")
