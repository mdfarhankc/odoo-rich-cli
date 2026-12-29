# Runs inside the container for `orc doctor` in Docker mode; reports what Odoo itself sees.
import subprocess

from odoo import sql_db
from odoo.tools.misc import find_in_path

data = {}
cr = sql_db.db_connect("postgres").cursor()
try:
    cr.execute("SHOW server_version")
    data["postgres"] = cr.fetchone()[0]
finally:
    cr.close()

if params["database"]:
    try:
        cr = sql_db.db_connect(params["database"]).cursor()
        try:
            cr.execute("SELECT latest_version FROM ir_module_module WHERE name = 'base'")
            row = cr.fetchone()
            data["db_version"] = row[0] if row else None
        finally:
            cr.close()
    except Exception as e:
        data["db_error"] = str(e).strip().splitlines()[0]

path = find_in_path("wkhtmltopdf")
data["wkhtmltopdf"] = path
if path:
    proc = subprocess.run(
        [path, "--version"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        universal_newlines=True,  # `text` needs Python 3.7
        timeout=30,
    )
    data["wkhtmltopdf_version"] = proc.stdout.strip()

_result = {"ok": True, "message": "probe", "data": data}
