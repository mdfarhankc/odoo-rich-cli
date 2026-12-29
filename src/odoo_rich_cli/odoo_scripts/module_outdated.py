# Runs without a registry, like module_states.py. Compares the manifest version on disk with
# the one stored at the last install or upgrade, the same way ir.module.module computes it.
from odoo import sql_db
from odoo.addons.base.models import ir_module
from odoo.tools.parse_version import parse_version

# Renamed to IrModuleModule in 19.0.
Module = getattr(ir_module, "IrModuleModule", None) or ir_module.Module

cr = sql_db.db_connect(params["database"]).cursor()
try:
    cr.execute(
        "SELECT name, latest_version FROM ir_module_module WHERE state = 'installed' ORDER BY name"
    )
    installed = cr.fetchall()
finally:
    cr.close()

rows = []
for name, in_db in installed:
    on_disk = (Module.get_module_info(name) or {}).get("version")
    # No manifest on disk: the module cannot be upgraded, so it is not reported.
    if on_disk and in_db and parse_version(on_disk) > parse_version(in_db):
        rows.append({"name": name, "installed": in_db, "available": on_disk})

_result = {"ok": True, "message": "%d module(s) to upgrade." % len(rows), "data": rows}
