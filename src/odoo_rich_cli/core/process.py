"""Runs other programs, with captured output or attached to the terminal."""

import os
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from odoo_rich_cli.core.project import ProjectError

CANCELLED = 130
TAIL_LINES = 20


@dataclass(frozen=True)
class Output:
    code: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.code == 0

    @property
    def text(self) -> str:
        return (self.stdout + self.stderr).strip()

    @property
    def error(self) -> str:
        """The last line, where programs put the actual error."""
        lines = (self.stderr.strip() or self.stdout.strip()).splitlines()
        return lines[-1] if lines else f"exit code {self.code}"


def capture(
    cmd: Sequence[str], *, cwd: Path | None = None, stdin: str = "", timeout: float | None = None
) -> Output:
    """Run `cmd` and return its output. Raises ProjectError when it cannot run or finish."""
    try:
        proc = subprocess.run(
            cmd,
            input=stdin,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            cwd=cwd,
            env=_env(),
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise ProjectError(f"{cmd[0]} did not finish within {timeout} seconds.") from None
    except OSError as e:
        raise _cannot_run(cmd, e) from e
    return Output(proc.returncode, proc.stdout, proc.stderr)


def attach(cmd: Sequence[str], cwd: Path) -> int:
    """Run `cmd` in the terminal. Returns its exit code, CANCELLED on Ctrl+C."""
    try:
        return subprocess.run(cmd, cwd=cwd, env=_env()).returncode
    except KeyboardInterrupt:
        return CANCELLED
    except OSError as e:
        raise _cannot_run(cmd, e) from e


def tail(text: str) -> str:
    return "\n".join(text.strip().splitlines()[-TAIL_LINES:])


def _env() -> dict[str, str]:
    # Python children (Odoo) would otherwise use the ANSI code page on Windows.
    return {**os.environ, "PYTHONIOENCODING": "utf-8"}


def _cannot_run(cmd: Sequence[str], error: OSError) -> ProjectError:
    reason = "not found" if isinstance(error, FileNotFoundError) else error.strerror
    return ProjectError(f"Cannot run {cmd[0]}: {reason}.")
