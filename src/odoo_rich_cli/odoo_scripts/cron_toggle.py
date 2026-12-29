cron = env["ir.cron"].sudo().with_context(active_test=False).browse(params["id"]).exists()
if not cron:
    raise Exception("Scheduled action with ID %d not found." % params["id"])
cron.active = not cron.active
env.cr.commit()
_result = {
    "ok": True,
    "message": "'%s' %s." % (cron.name, "enabled" if cron.active else "disabled"),
}
