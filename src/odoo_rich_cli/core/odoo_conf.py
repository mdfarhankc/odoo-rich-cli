import configparser
import os
from dataclasses import dataclass
from pathlib import Path

from odoo_rich_cli.core.project import ProjectError

ODOO_CONF = "odoo.conf"
DEFAULT_HTTP_PORT = 8069

# Odoo writes "False" for options that are unset.
_UNSET = {"", "false", "none"}


@dataclass(frozen=True)
class OdooConf:
    path: Path
    db_name: str
    addons_path: tuple[str, ...]
    list_db: bool
    db_host: str
    db_port: str
    db_user: str
    db_password: str
    http_port: int
    bin_path: str


def read_conf(path: Path) -> OdooConf:
    if not path.is_file():
        raise ProjectError(f"Config file not found: {path}")

    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(path, encoding="utf-8")
    except configparser.Error as e:
        raise ProjectError(f"Cannot parse {path}: {e}") from e

    def get(key: str) -> str:
        value = parser.get("options", key, fallback="").strip()
        return "" if value.lower() in _UNSET else value

    addons = tuple(p.strip() for p in get("addons_path").split(",") if p.strip())
    return OdooConf(
        path=path,
        db_name=get("db_name"),
        addons_path=addons,
        list_db=parser.get("options", "list_db", fallback="True").strip().lower() != "false",
        db_host=get("db_host"),
        db_port=get("db_port"),
        db_user=get("db_user"),
        db_password=get("db_password"),
        http_port=_port(get("http_port") or get("xmlrpc_port")),
        bin_path=get("bin_path"),
    )


def _port(value: str) -> int:
    try:
        return int(value) if value else DEFAULT_HTTP_PORT
    except ValueError:
        return DEFAULT_HTTP_PORT


def addons_dir(root: Path, value: str) -> Path:
    """An addons_path entry as Odoo reads it: ~ and $VARS expanded, relative to the project."""
    return root / os.path.expandvars(os.path.expanduser(value))
