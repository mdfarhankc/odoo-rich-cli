from odoo.service import db

name = params["name"]
if db.exp_db_exist(name):
    raise Exception("Database '%s' already exists. Drop it first or pick another name." % name)
if params["neutralize"]:
    # Odoo 16+ only; orc neutralizes 14/15 copies separately.
    db.restore_db(name, params["input"], copy=params["copy"], neutralize_database=True)
else:
    db.restore_db(name, params["input"], copy=params["copy"])
_result = {"ok": True, "message": "Database '%s' restored from %s." % (name, params["input"])}
