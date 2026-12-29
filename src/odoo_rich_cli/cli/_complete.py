"""Values offered on TAB. They come from disk only: starting Odoo would take seconds."""

from pathlib import Path

from odoo_rich_cli.core.odoo_conf import ODOO_CONF, addons_dir, read_conf
from odoo_rich_cli.core.project import Project, ProjectError, find_project


def complete_project_command(incomplete: str) -> list[tuple[str, str]]:
    try:
        commands = find_project().settings.commands
    except ProjectError:
        return []  # Completion has no way to show an error; the command itself will.
    return [(name, line) for name, line in commands.items() if name.startswith(incomplete)]


def complete_module(incomplete: str) -> list[str]:
    """Module folders in the addons paths; Odoo's own only once something is typed."""
    try:
        project = find_project()
        own, core = _addons_dirs(project)
    except ProjectError:
        return []
    folders = own + core if incomplete else own
    return sorted(
        {
            manifest.parent.name
            for folder in folders
            for manifest in folder.glob("*/__manifest__.py")
            if manifest.parent.name.startswith(incomplete)
        }
    )


def _addons_dirs(project: Project) -> tuple[list[Path], list[Path]]:
    """(the project's folders, Odoo's own folders)."""
    folders = list(project.settings.custom_addons)
    if not project.is_docker:
        conf = read_conf(project.settings.config or project.root / ODOO_CONF)
        folders += [addons_dir(project.root, value) for value in conf.addons_path]
    core: list[Path] = []
    if project.odoo_dir is not None:
        core = [project.odoo_dir / "addons", project.odoo_dir / "odoo" / "addons"]
    core = [folder.resolve() for folder in core]
    return [f for f in folders if f.resolve() not in core], core
