from odoo.service import db
from odoo.tools import config

if not config["list_db"]:
    raise Exception("Database management is disabled (list_db = False in the Odoo config).")

name = params["name"]
if "env" in globals() and env.cr.dbname == name:
    raise Exception(
        "Refusing to drop '%s': orc is connected to it. Use -d to connect elsewhere." % name
    )
if not db.exp_db_exist(name):
    raise Exception("Database '%s' does not exist." % name)
db.exp_drop(name)
_result = {"ok": True, "message": "Database '%s' dropped." % name}
