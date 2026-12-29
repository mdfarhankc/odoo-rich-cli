# Runs without a registry (-d ""): loading one fails when the code has fields the database
# does not have yet, for example right after pulling changes and before upgrading.
from odoo import sql_db

cr = sql_db.db_connect(params["database"]).cursor()
try:
    cr.execute(
        "SELECT name, state FROM ir_module_module WHERE name = ANY(%s)", (params["modules"],)
    )
    states = dict(cr.fetchall())
finally:
    cr.close()
_result = {"ok": True, "message": "Module states retrieved.", "data": states}
