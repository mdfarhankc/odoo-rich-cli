"""Where and how Odoo runs: a local checkout or a Docker Compose service."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from odoo_rich_cli.core.project import (
    Interpreter,
    Project,
    ProjectError,
    odoo_version,
)

if TYPE_CHECKING:
    from odoo_rich_cli.core.settings import DockerSettings

_ODOO_VERSION_RE = re.compile(r"(\d+)\.\d+")
DOCKER_TIMEOUT = 60
DOCKER_DOWN = "Docker is not running (start Docker Desktop or the Docker service)."
_DOCKER_DOWN_MARKERS = (
    "failed to connect to the docker api",
    "cannot connect to the docker daemon",
    "is the docker daemon running",
)


def explain_docker_failure(output: str) -> str | None:
    """A plain explanation for Docker's own connection errors, or None."""
    text = output.lower()
    return DOCKER_DOWN if any(marker in text for marker in _DOCKER_DOWN_MARKERS) else None


def child_env() -> dict[str, str]:
    return {**os.environ, "PYTHONIOENCODING": "utf-8"}


class Backend(ABC):
    """Builds the command lines that run Odoo, and moves files to and from it."""

    cwd: Path

    @abstractmethod
    def command(self, args: Sequence[str], *, tty: bool = False) -> list[str]:
        """Full argv that runs `odoo-bin ARGS`."""

    @abstractmethod
    def config_args(self) -> list[str]:
        """The -c argument for Odoo, if any."""

    @abstractmethod
    def odoo_version(self) -> int | None: ...

    @abstractmethod
    def describe(self) -> str: ...

    @abstractmethod
    def temp_path(self, suffix: str) -> str:
        """A fresh path where Odoo can write a file."""

    @abstractmethod
    def copy_out(self, path: str, dest: Path) -> None:
        """Move a file Odoo wrote at `path` to `dest` on the host."""

    @abstractmethod
    def copy_in(self, source: Path) -> str:
        """Make a host file readable by Odoo; returns the path Odoo should use."""

    @abstractmethod
    def remove(self, path: str) -> None:
        """Remove a file created by temp_path or copy_in."""


@dataclass
class LocalBackend(Backend):
    project: Project
    python: Interpreter
    conf_path: Path

    def __post_init__(self) -> None:
        self.cwd = self.project.root

    def command(self, args: Sequence[str], *, tty: bool = False) -> list[str]:
        if self.project.odoo_bin is None:
            raise ProjectError("No odoo-bin in this project.")
        return [str(self.python.path), str(self.project.odoo_bin), *args]

    def config_args(self) -> list[str]:
        return ["-c", str(self.conf_path)]

    def odoo_version(self) -> int | None:
        return odoo_version(self.project)

    def describe(self) -> str:
        return f"{self.python.path} ({self.python.source})"

    def temp_path(self, suffix: str) -> str:
        return str(Path(tempfile.gettempdir()) / f"orc-{uuid.uuid4().hex}{suffix}")

    def copy_out(self, path: str, dest: Path) -> None:
        shutil.move(path, dest)

    def copy_in(self, source: Path) -> str:
        # Local Odoo reads host files directly.
        return str(source)

    def remove(self, path: str) -> None:
        # Only temp files are ever removed; copy_in returns the user's own file.
        if Path(path).name.startswith("orc-"):
            Path(path).unlink(missing_ok=True)


@dataclass
class DockerBackend(Backend):
    project: Project
    docker: "DockerSettings"
    _version: int | None = field(default=None, init=False)
    _version_read: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        self.cwd = self.project.root

    def compose(self, *args: str) -> list[str]:
        files = [arg for f in self.docker.compose_files for arg in ("-f", str(f))]
        return ["docker", "compose", *files, *args]

    def exec_command(self, args: Sequence[str], *, tty: bool = False, user: str = "") -> list[str]:
        """Raw `docker compose exec` without the Odoo command prefix."""
        flags = [] if tty else ["-T"]
        if user:
            flags += ["-u", user]
        return self.compose("exec", *flags, self.docker.service, *args)

    def command(self, args: Sequence[str], *, tty: bool = False) -> list[str]:
        return self.exec_command([*self.docker.command, *args], tty=tty)

    def config_args(self) -> list[str]:
        # Without -c the container's ODOO_RC (/etc/odoo/odoo.conf in the official image) applies.
        return ["-c", self.docker.config] if self.docker.config else []

    def serve_command(self) -> list[str]:
        return self.compose("up", self.docker.service)

    def odoo_version(self) -> int | None:
        if not self._version_read:
            self._version_read = True
            ok, output = self._run(self.exec_command(["odoo", "--version"]))
            match = _ODOO_VERSION_RE.search(output) if ok else None
            self._version = int(match.group(1)) if match else None
        return self._version

    def describe(self) -> str:
        return f"docker compose service '{self.docker.service}'"

    def is_running(self) -> tuple[bool, str]:
        ok, output = self._run(
            self.compose("ps", "--status", "running", "--format", "json", self.docker.service)
        )
        if not ok:
            return False, output
        containers = _compose_ps_rows(output)
        if not containers:
            return False, f"service '{self.docker.service}' is not running"
        name = containers[0].get("Name", self.docker.service)
        return True, f"container {name} running"

    def temp_path(self, suffix: str) -> str:
        return f"/tmp/orc-{uuid.uuid4().hex}{suffix}"

    def copy_out(self, path: str, dest: Path) -> None:
        self._check(self.compose("cp", f"{self.docker.service}:{path}", str(dest)), "copy from")
        self.remove(path)

    def copy_in(self, source: Path) -> str:
        target = self.temp_path(source.suffix)
        self._check(self.compose("cp", str(source), f"{self.docker.service}:{target}"), "copy to")
        # Files copied in are owned by root; Odoo only needs to read them.
        self._check(self.exec_command(["chmod", "a+r", target], user="root"), "chmod in")
        return target

    def remove(self, path: str) -> None:
        # /tmp is sticky and copied files are root-owned, so remove as root.
        self._run(self.exec_command(["rm", "-f", path], user="root"))

    def _run(self, cmd: list[str]) -> tuple[bool, str]:
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                cwd=self.cwd,
                timeout=DOCKER_TIMEOUT,
            )
        except FileNotFoundError:
            return False, "docker not found on PATH"
        except subprocess.TimeoutExpired:
            return False, f"timed out after {DOCKER_TIMEOUT}s: {' '.join(cmd)}"
        output = (proc.stdout + proc.stderr).strip()
        return proc.returncode == 0, output

    def _check(self, cmd: list[str], action: str) -> None:
        ok, output = self._run(cmd)
        if not ok:
            raise ProjectError(f"docker {action} container failed: {output}")


def _compose_ps_rows(output: str) -> list[dict[str, object]]:
    """Compose prints JSON Lines (v2.21+) or, in older versions, one JSON array."""
    text = output.strip()
    if text.startswith("["):
        rows: list[dict[str, object]] = json.loads(text)
        return rows
    return [json.loads(line) for line in text.splitlines() if line.strip().startswith("{")]


def project_odoo_version(project: Project) -> int | None:
    """Odoo major version from the local checkout, or from the container in Docker mode."""
    if project.settings.docker is not None:
        return DockerBackend(project, project.settings.docker).odoo_version()
    return odoo_version(project)
