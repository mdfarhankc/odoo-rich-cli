import subprocess
import sys
from pathlib import Path

import pytest

from odoo_rich_cli.core.context import resolve_context
from odoo_rich_cli.core.odoo_conf import read_conf
from odoo_rich_cli.core.project import (
    ProjectError,
    custom_module,
    find_project,
    load_settings,
    odoo_version,
    resolve_interpreter,
)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# --- discovery ---


def test_project_without_settings_file(project: Path) -> None:
    found = find_project()
    assert found.root == project
    assert found.settings_file is None


def test_not_an_odoo_project(tmp_path: Path) -> None:
    with pytest.raises(ProjectError, match="Not an Odoo project"):
        find_project(tmp_path)


def test_settings_file_found_from_subdirectory(project: Path) -> None:
    _write(project / ".orc.toml", 'database = "from_toml"\n')
    sub = project / "custom_addons" / "my_module"
    sub.mkdir(parents=True)
    found = find_project(sub)
    assert found.root == project
    assert found.settings.database == "from_toml"


def test_odoo_bin_in_subfolder(tmp_path: Path) -> None:
    _write(tmp_path / "odoo" / "odoo-bin", "")
    _write(tmp_path / ".orc.toml", 'odoo_bin = "odoo/odoo-bin"\n')
    found = find_project(tmp_path)
    assert found.odoo_bin == tmp_path / "odoo" / "odoo-bin"
    assert found.odoo_dir == tmp_path / "odoo"


def test_missing_configured_odoo_bin(tmp_path: Path) -> None:
    _write(tmp_path / ".orc.toml", 'odoo_bin = "nope/odoo-bin"\n')
    with pytest.raises(ProjectError, match="odoo-bin not found"):
        find_project(tmp_path)


# --- .orc.toml validation ---


@pytest.mark.parametrize(
    ("content", "error"),
    [
        ('databse = "x"\n', "databse: unknown key"),
        ("database = 5\n", "database: must be text in quotes"),
        ('database = ""\n', "database: must not be empty"),
        ('custom_addons = "addons"\n', "must be a list"),
        ("this is not toml", "Invalid TOML"),
    ],
)
def test_invalid_settings(tmp_path: Path, content: str, error: str) -> None:
    with pytest.raises(ProjectError, match=error):
        load_settings(_write(tmp_path / ".orc.toml", content))


def test_settings_paths_resolve_from_file(tmp_path: Path) -> None:
    settings = load_settings(
        _write(tmp_path / ".orc.toml", 'config = "conf/odoo.conf"\ncustom_addons = ["a", "b"]\n')
    )
    assert settings.config == tmp_path / "conf" / "odoo.conf"
    assert settings.custom_addons == (tmp_path / "a", tmp_path / "b")


# --- Odoo version ---


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("version_info = (14, 0, 0, FINAL, 0, '')", 14),
        ("version_info = (18, 0, 0, FINAL, 0, '')", 18),
        ("version_info = ('saas~17', 2, 0, FINAL, 0, '')", None),
    ],
)
def test_odoo_version(project: Path, line: str, expected: int | None) -> None:
    _write(project / "odoo" / "release.py", f"# header\n{line}\n")
    assert odoo_version(find_project()) == expected


def test_odoo_version_missing_file(project: Path) -> None:
    (project / "odoo" / "release.py").unlink()
    assert odoo_version(find_project()) is None


# --- interpreter ---


def test_interpreter_from_settings_wins(project: Path) -> None:
    _write(project / ".orc.toml", f'python = "{Path(sys.executable).as_posix()}"\n')
    python = resolve_interpreter(find_project())
    assert python.source == ".orc.toml"


def test_interpreter_from_settings_missing(project: Path) -> None:
    _write(project / ".orc.toml", 'python = "missing/python"\n')
    with pytest.raises(ProjectError, match="not found"):
        resolve_interpreter(find_project())


def test_interpreter_from_virtual_env(project: Path) -> None:
    assert resolve_interpreter(find_project()).source == "$VIRTUAL_ENV"


def test_interpreter_from_project_venv(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VIRTUAL_ENV")
    _write(project / ".venv" / "Scripts" / "python.exe", "")
    python = resolve_interpreter(find_project())
    assert python.source == "./.venv"


def test_no_interpreter_found(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VIRTUAL_ENV")
    monkeypatch.setattr("importlib.util.find_spec", lambda name: None)
    with pytest.raises(ProjectError, match="Cannot find the Python environment"):
        resolve_interpreter(find_project())


def test_own_python_used_when_it_has_odoo_deps(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("VIRTUAL_ENV")
    monkeypatch.setattr("importlib.util.find_spec", lambda name: object())
    assert resolve_interpreter(find_project()).source == "orc's own Python"


# --- odoo.conf ---


def test_conf_unset_values_and_flags(tmp_path: Path) -> None:
    conf = read_conf(
        _write(
            tmp_path / "odoo.conf",
            "[options]\ndb_name = False\naddons_path = a, b ,\ndb_password = p%ss\n",
        )
    )
    assert conf.db_name == ""
    assert conf.addons_path == ("a", "b")
    assert conf.db_password == "p%ss"


def test_conf_missing(tmp_path: Path) -> None:
    with pytest.raises(ProjectError, match="Config file not found"):
        read_conf(tmp_path / "odoo.conf")


# --- context precedence ---


def test_database_precedence(project: Path) -> None:
    assert resolve_context().database == "test_db"
    _write(project / ".orc.toml", 'database = "from_toml"\n')
    assert resolve_context().database == "from_toml"
    assert resolve_context(database="from_flag").database == "from_flag"


def test_config_from_settings(project: Path) -> None:
    _write(project / "conf" / "dev.conf", "[options]\ndb_name = dev\n")
    _write(project / ".orc.toml", 'config = "conf/dev.conf"\n')
    assert resolve_context().database == "dev"


def test_database_required(project: Path) -> None:
    _write(project / "odoo.conf", "[options]\n")
    with pytest.raises(ProjectError, match="No database specified"):
        resolve_context()
    assert resolve_context(need_db=False).database == ""


def test_every_settings_problem_is_reported_at_once(tmp_path: Path) -> None:
    text = 'databse = "x"\npython = ""\n[docker]\ncompose_files = [1]\n'
    with pytest.raises(ProjectError) as info:
        load_settings(_write(tmp_path / ".orc.toml", text))
    message = str(info.value)
    for problem in (
        "databse: unknown key",
        "python: must be a non-empty path",
        "docker.service: is required",
        "docker.compose_files.0: must be a non-empty path",
    ):
        assert problem in message


def test_help_does_not_load_pydantic() -> None:
    # It costs about 120 ms; only commands that read settings should pay for it.
    code = (
        "import sys; sys.argv = ['orc', '--help']\n"
        "from odoo_rich_cli.cli import entrypoint\n"
        "try: entrypoint()\nexcept SystemExit: pass\n"
        "print('LOADED' if 'pydantic' in sys.modules else 'LAZY')"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout
    assert out.strip().endswith("LAZY")


@pytest.mark.parametrize("entry", ["custom", "custom/catering"])
def test_custom_addons_accepts_folders_and_single_modules(project: Path, entry: str) -> None:
    _write(project / "custom" / "catering" / "__manifest__.py", "{}")
    _write(project / ".orc.toml", f'custom_addons = ["{entry}"]\n')
    assert custom_module(find_project(), "catering") == project / "custom" / "catering"
    assert custom_module(find_project(), "other") is None
