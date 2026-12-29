crons = env["ir.cron"].sudo().with_context(active_test=False).search([], order="name")
_result = {
    "ok": True,
    "message": "%d scheduled action(s) found." % len(crons),
    "data": [
        {
            "id": c.id,
            "name": c.name,
            "active": c.active,
            "interval_number": c.interval_number,
            "interval_type": c.interval_type,
            "model": c.model_id.model or "",
            "user": c.user_id.login or "",
        }
        for c in crons
    ],
}
