from odoo.service import db

name = params["name"]
if not db.exp_db_exist(name):
    raise Exception("Database '%s' does not exist." % name)
db.exp_drop(name)
_result = {"ok": True, "message": "Database '%s' dropped." % name}
