crons = env["ir.cron"].sudo().search([("active", "=", True)])
ids = crons.ids
if crons:
    crons.write({"active": False})
    env.cr.commit()
message = "%d scheduled action(s) disabled." % len(ids)
if ids:
    message += " IDs: %s." % ", ".join(str(i) for i in ids)
_result = {"ok": True, "message": message}
