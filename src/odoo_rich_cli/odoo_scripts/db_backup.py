from odoo.service import db
from odoo.tools import config

if not config["list_db"]:
    raise Exception("Database management is disabled (list_db = False in the Odoo config).")

name = params["name"]
output = params["output"]
if not db.exp_db_exist(name):
    raise Exception("Database '%s' does not exist." % name)
with open(output, "wb") as stream:
    db.dump_db(name, stream, "zip")
_result = {"ok": True, "message": "Database '%s' backed up to %s." % (name, output)}
