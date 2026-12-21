from dataclasses import dataclass
from pathlib import Path

from odoo_rich_cli.core.odoo_conf import ODOO_CONF, OdooConf, read_conf
from odoo_rich_cli.core.project import (
    PROJECT_FILE,
    Interpreter,
    Project,
    ProjectError,
    find_project,
    resolve_interpreter,
)


@dataclass(frozen=True)
class Context:
    """Everything needed to run odoo-bin for one command."""

    project: Project
    conf: OdooConf
    database: str
    python: Interpreter


def resolve_context(
    config: str | None = None,
    database: str | None = None,
    *,
    need_db: bool = True,
) -> Context:
    """Precedence for both values: command-line flag, then .orc.toml, then odoo.conf."""
    project = find_project()
    conf_path = (
        Path(config).resolve() if config else project.settings.config or project.root / ODOO_CONF
    )
    conf = read_conf(conf_path)

    db = database or project.settings.database or conf.db_name
    if need_db and not db:
        raise ProjectError(
            f"No database specified. Pass -d <database>, set 'database' in {PROJECT_FILE}, "
            f"or set db_name in {conf_path.name}."
        )

    return Context(
        project=project, conf=conf, database=db or "", python=resolve_interpreter(project)
    )
