import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from odoo_rich_cli.core import setup
from odoo_rich_cli.core.project import ProjectError, min_python
from odoo_rich_cli.core.setup import Candidate, choose, detect, find_venvs, probe


@pytest.mark.parametrize(
    ("odoo", "expected"),
    [(14, (3, 6)), (15, (3, 7)), (16, (3, 7)), (17, (3, 10)), (19, (3, 10)), (None, (3, 6))],
)
def test_min_python(odoo: int | None, expected: tuple[int, int]) -> None:
    assert min_python(odoo) == expected


def _venv(path: Path) -> Path:
    path.mkdir(parents=True)
    (path / "pyvenv.cfg").write_text("home = x\n")
    return path


def test_find_venvs_in_project_and_next_to_it(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    inside = _venv(root / ".venv")
    sibling = _venv(tmp_path / "venv14")
    (tmp_path / "not_a_venv").mkdir()
    assert find_venvs(root) == [inside, sibling]


def _candidate(root: Path, name: str, problem: str = "") -> Candidate:
    venv = root / name
    return Candidate(venv, (3, 8), problem)


def test_choose_prefers_versioned_name_then_project_local(tmp_path: Path) -> None:
    root = tmp_path / "project"
    local = _candidate(root, ".venv")
    versioned = _candidate(tmp_path, "venv14")
    other = _candidate(tmp_path, "tools-venv")
    broken = _candidate(tmp_path, "venv14-old", problem="psycopg2 not installed")

    assert choose([other, local, versioned, broken], root, 14) == versioned
    assert choose([other, local], root, 14) == local
    assert choose([broken], root, 14) is None


def test_probe_reports_non_odoo_environment(tmp_path: Path) -> None:
    venv = _venv(tmp_path / "plain")
    scripts = venv / ("Scripts" if sys.platform == "win32" else "bin")
    scripts.mkdir()
    python = scripts / ("python.exe" if sys.platform == "win32" else "python")
    python.write_text("")  # never executed: subprocess.run is mocked
    with patch("odoo_rich_cli.core.process.subprocess.run") as run:
        run.return_value.stderr = ""
        run.return_value.returncode = 1
        assert probe(venv, 17).problem.startswith("psycopg2 not installed")
        run.return_value.returncode = 0
        run.return_value.stdout = "3.8\n"
        assert "older than 3.10" in probe(venv, 17).problem
        run.return_value.stdout = "3.12\n"
        assert probe(venv, 17).usable
        assert probe(python, 17).usable  # init --python also accepts the executable


def test_detect_local_writes_python_and_comments_the_rest(project: Path) -> None:
    sibling = _venv(project.parent / f"venv-for-{project.name}")
    chosen = Candidate(sibling, (3, 12), "")
    with (
        patch.object(setup, "find_venvs", return_value=[sibling]),
        patch.object(setup, "probe", return_value=chosen),
        patch.object(setup, "_single_database", return_value="db1"),
    ):
        detection = detect(project)
    assert f'python = "../{sibling.name}"' in detection.content
    assert 'database = "db1"' in detection.content
    assert "# custom_addons" in detection.content
    assert detection.odoo_version == 17


def test_detect_docker_picks_the_odoo_service(tmp_path: Path) -> None:
    (tmp_path / "compose.yaml").write_text("services: {}\n")
    with patch.object(setup, "compose_services", return_value=(["web"], ["db", "web"])):
        detection = detect(tmp_path)
    assert '[docker]\nservice = "web"' in detection.content


def test_detect_docker_asks_when_ambiguous(tmp_path: Path) -> None:
    (tmp_path / "compose.yaml").write_text("services: {}\n")
    with patch.object(setup, "compose_services", return_value=([], ["db", "app"])):
        detection = detect(tmp_path)
    assert any("set 'service' by hand; candidates: db, app" in n for n in detection.notes)


def test_detect_outside_a_project(tmp_path: Path) -> None:
    with pytest.raises(ProjectError, match="No odoo-bin and no compose file"):
        detect(tmp_path)
