from odoo.service import db

databases = db.list_dbs(force=True)
_result = {"ok": True, "message": "%d database(s) found." % len(databases), "data": databases}
