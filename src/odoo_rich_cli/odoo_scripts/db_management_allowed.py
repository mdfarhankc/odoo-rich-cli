# Runs before every script that changes databases.
from odoo.tools import config

if not config["list_db"]:
    raise Exception("Database management is disabled (list_db = False in the Odoo config).")
