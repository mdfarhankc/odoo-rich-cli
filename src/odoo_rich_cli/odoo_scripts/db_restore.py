from odoo.service import db
from odoo.tools import config

if not config["list_db"]:
    raise Exception("Database management is disabled (list_db = False in the Odoo config).")

name = params["name"]
if db.exp_db_exist(name):
    raise Exception("Database '%s' already exists. Drop it first or pick another name." % name)
if params["neutralize"]:
    # Odoo 16+ only; orc neutralizes 14/15 copies separately.
    db.restore_db(name, params["input"], copy=params["copy"], neutralize_database=True)
else:
    db.restore_db(name, params["input"], copy=params["copy"])
_result = {"ok": True, "message": "Database '%s' restored from %s." % (name, params["input"])}
