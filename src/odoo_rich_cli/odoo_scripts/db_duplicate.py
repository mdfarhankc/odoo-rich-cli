from odoo.service import db

source = params["source"]
target = params["target"]
if not db.exp_db_exist(source):
    raise Exception("Source database '%s' does not exist." % source)
if db.exp_db_exist(target):
    raise Exception("Target database '%s' already exists." % target)
db.exp_duplicate_database(source, target)
_result = {"ok": True, "message": "Duplicated '%s' to '%s'." % (source, target)}
