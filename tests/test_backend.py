from pathlib import Path
from unittest.mock import patch

import pytest

from odoo_rich_cli.core import operations
from odoo_rich_cli.core.backend import (
    DOCKER_DOWN,
    DockerBackend,
    LocalBackend,
    _compose_ps_rows,
    explain_docker_failure,
)
from odoo_rich_cli.core.context import resolve_context
from odoo_rich_cli.core.project import ProjectError, find_project, load_settings
from odoo_rich_cli.core.runner import ShellResult


def _docker_project(tmp_path: Path, extra: str = "") -> Path:
    (tmp_path / ".orc.toml").write_text(
        f'database = "db1"\n\n[docker]\nservice = "web"\n{extra}', encoding="utf-8"
    )
    return tmp_path


def test_local_backend_runs_odoo_bin_with_project_python(project: Path) -> None:
    ctx = resolve_context()
    assert isinstance(ctx.backend, LocalBackend)
    cmd = ctx.backend.command(["shell"])
    assert cmd[1:] == [str(project / "odoo-bin"), "shell"]
    assert ctx.backend.config_args() == ["-c", str(project / "odoo.conf")]


def test_docker_project_needs_no_local_odoo_bin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(_docker_project(tmp_path))
    project = find_project()
    assert project.is_docker
    assert project.odoo_bin is None

    ctx = resolve_context()
    assert isinstance(ctx.backend, DockerBackend)
    assert ctx.conf is None
    assert ctx.database == "db1"


def test_docker_command_goes_through_the_image_entrypoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(_docker_project(tmp_path, 'compose_files = ["dev.yml"]\n'))
    backend = resolve_context().backend
    assert isinstance(backend, DockerBackend)

    assert backend.command(["shell", "--no-http"]) == [
        "docker", "compose", "-f", str(tmp_path / "dev.yml"),
        "exec", "-T", "web", "/entrypoint.sh", "odoo", "shell", "--no-http",
    ]  # fmt: skip
    assert backend.command(["shell"], tty=True)[5:7] == ["web", "/entrypoint.sh"]
    assert backend.config_args() == []
    assert backend.serve_command()[-2:] == ["up", "web"]


def test_docker_config_flag_names_the_container_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(_docker_project(tmp_path))
    backend = resolve_context(config="/etc/odoo/dev.conf").backend
    assert backend.config_args() == ["-c", "/etc/odoo/dev.conf"]


def test_docker_custom_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(_docker_project(tmp_path, 'command = ["odoo"]\n'))
    assert resolve_context().backend.command(["shell"])[-2:] == ["odoo", "shell"]


@pytest.mark.parametrize(
    ("docker", "error"),
    [
        ('[docker]\ncompose_files = ["a.yml"]\n', "docker.service: is required"),
        ('[docker]\nservice = "web"\nimage = "x"\n', "docker.image: unknown key"),
        ('[docker]\nservice = "web"\ncommand = []\n', "must not be empty"),
        ('[docker]\nservice = "web"\ncommand = "odoo"\n', "docker.command: must be a list"),
        ('docker = "web"\n', "must be a table"),
    ],
)
def test_invalid_docker_settings(tmp_path: Path, docker: str, error: str) -> None:
    path = tmp_path / ".orc.toml"
    path.write_text(docker, encoding="utf-8")
    with pytest.raises(ProjectError, match=error):
        load_settings(path)


@pytest.mark.parametrize(
    "output",
    [
        '{"Name": "proj-odoo-1", "State": "running"}\n',
        '[{"Name": "proj-odoo-1", "State": "running"}]',
    ],
)
def test_compose_ps_both_json_formats(output: str) -> None:
    assert _compose_ps_rows(output)[0]["Name"] == "proj-odoo-1"
    assert _compose_ps_rows("") == []


def test_docker_connection_errors_are_explained() -> None:
    windows = "failed to connect to the docker API at npipe:////./pipe/dockerDesktopLinuxEngine"
    linux = "Cannot connect to the Docker daemon at unix:///var/run/docker.sock."
    assert explain_docker_failure(windows) == DOCKER_DOWN
    assert explain_docker_failure(linux) == DOCKER_DOWN
    assert explain_docker_failure('service "odoo" is not running') is None


@pytest.mark.parametrize(("version", "native"), [(14, False), (15, False), (16, True), (19, True)])
def test_safe_restore_uses_native_neutralize_from_16(
    project: Path, version: int, native: bool
) -> None:
    ctx = resolve_context()
    calls: list[tuple[str, dict[str, object]]] = []

    def fake_run(
        c: object, payload: str, params: dict[str, object] | None = None, **_: object
    ) -> ShellResult:
        calls.append((payload, params or {}))
        return ShellResult(True, "done")

    backup = project / "b.zip"
    backup.write_bytes(b"x")
    with (
        patch.object(type(ctx.backend), "odoo_version", return_value=version),
        patch.object(operations, "run_script", side_effect=fake_run),
    ):
        result = operations.db_restore(ctx, "copy", backup, copy=True, neutralize=True)

    assert result.success
    assert calls[0][1]["neutralize"] is native
    assert len(calls) == (1 if native else 2)  # 14/15: restore, then the legacy script
