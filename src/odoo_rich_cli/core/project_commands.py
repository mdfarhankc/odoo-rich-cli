"""Project commands: names in .orc.toml that stand for an orc command line."""

import shlex
from collections.abc import Mapping, Sequence
from pathlib import Path

from odoo_rich_cli.core.project import PROJECT_FILE, ProjectError

# Options before the subcommand whose next argument is a value, not a command.
_VALUE_FLAGS = ("-c", "--config", "-d", "--database")


def find_call(args: Sequence[str]) -> tuple[int, int, str] | None:
    """(start, end, name) of -C NAME among the options before the subcommand."""
    return _find_option(args, "-C", "--command")


def mistyped_call(args: Sequence[str], commands: Mapping[str, str]) -> str | None:
    """The project command meant by -c NAME (-c is the config file), if that is a typo."""
    found = _find_option(args, "-c", "--config")
    if found and found[2] in commands and not Path(found[2]).exists():
        return found[2]
    return None


def _find_option(args: Sequence[str], short: str, long: str) -> tuple[int, int, str] | None:
    i = 0
    while i < len(args):
        arg = args[i]
        if arg in (short, long):
            # Without a name, leave it to the parser to report the missing value.
            return (i, i + 2, args[i + 1]) if i + 1 < len(args) else None
        if arg.startswith(f"{long}="):
            return i, i + 1, arg.partition("=")[2]
        if arg.startswith(short):
            return i, i + 1, arg[2:]
        if not arg.startswith("-") or arg == "--":
            return None
        i += 2 if arg in _VALUE_FLAGS else 1
    return None


def split_command(name: str, line: str) -> list[str]:
    """Split like a shell, but keep backslashes so Windows paths work unquoted."""
    lexer = shlex.shlex(line, posix=True, punctuation_chars=False)
    lexer.whitespace_split = True
    lexer.escape = ""
    lexer.commenters = ""
    try:
        words = list(lexer)
    except ValueError as e:
        raise ProjectError(f"Command '{name}' in {PROJECT_FILE}: {e}.") from e
    words = words[1:] if words[:1] == ["orc"] else words
    if not words:
        raise ProjectError(f"Command '{name}' in {PROJECT_FILE} is empty.")
    if find_call(words):
        raise ProjectError(f"Command '{name}' in {PROJECT_FILE} cannot use -C itself.")
    return words


def expand(args: Sequence[str], commands: Mapping[str, str]) -> list[str]:
    """Replace -C NAME with its command line; everything around it is kept."""
    call = find_call(args)
    if call is None:
        return list(args)
    start, end, name = call
    if name not in commands:
        known = (
            "Available: " + ", ".join(sorted(commands))
            if commands
            else f'Add it to {PROJECT_FILE}:\n[commands]\n{name or "name"} = "module upgrade my_module"'
        )
        raise ProjectError(f"Unknown project command '{name}'. {known}")
    return [*args[:start], *split_command(name, commands[name]), *args[end:]]
