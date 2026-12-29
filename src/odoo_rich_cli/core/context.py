from dataclasses import dataclass
from pathlib import Path

from odoo_rich_cli.core.backend import Backend, DockerBackend, LocalBackend
from odoo_rich_cli.core.odoo_conf import ODOO_CONF, OdooConf, read_conf
from odoo_rich_cli.core.project import (
    PROJECT_FILE,
    Project,
    ProjectError,
    find_project,
    resolve_interpreter,
)


@dataclass(frozen=True)
class Context:
    """Everything needed to run Odoo for one command."""

    project: Project
    backend: Backend
    database: str
    conf: OdooConf | None  # The host odoo.conf; None in Docker mode.


def resolve_context(
    config: str | None = None,
    database: str | None = None,
    *,
    need_db: bool = True,
) -> Context:
    """Precedence for both values: command-line flag, then .orc.toml, then odoo.conf."""
    project = find_project()
    if project.settings.docker is not None:
        return _docker_context(project, config, database)

    path = conf_path(project, config)
    conf = read_conf(path)
    db = database_name(project, conf, database)
    if need_db and not db:
        raise ProjectError(
            f"No database specified. Pass -d <database>, set 'database' in {PROJECT_FILE}, "
            f"or set db_name in {path.name}."
        )

    backend = LocalBackend(project, resolve_interpreter(project), path)
    return Context(project=project, backend=backend, database=db, conf=conf)


def conf_path(project: Project, config: str | None) -> Path:
    if config:
        return Path(config).resolve()
    return project.settings.config or project.root / ODOO_CONF


def database_name(project: Project, conf: OdooConf, database: str | None) -> str:
    return database or project.settings.database or conf.db_name


def _docker_context(project: Project, config: str | None, database: str | None) -> Context:
    docker = project.settings.docker
    assert docker is not None
    if config:
        # In Docker mode -c names the config file inside the container.
        docker = docker.model_copy(update={"config": config})
    # No database requirement here: the container's own odoo.conf may set db_name, and
    # the shell wrapper reports a missing database clearly.
    db = database or project.settings.database or ""
    return Context(project=project, backend=DockerBackend(project, docker), database=db, conf=None)
