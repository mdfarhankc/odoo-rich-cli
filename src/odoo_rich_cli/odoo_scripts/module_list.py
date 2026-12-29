state = params["state"]
domain = [("state", "=", state)] if state else []
modules = env["ir.module.module"].search(domain, order="name")
_result = {
    "ok": True,
    "message": "%d module(s) found." % len(modules),
    "data": [
        {
            "name": m.shortdesc or m.name,
            "technical_name": m.name,
            "state": m.state,
            "version": m.installed_version or m.latest_version or "",
        }
        for m in modules
    ],
}
