modules = env["ir.module.module"].search([("name", "in", params["modules"])])
_result = {
    "ok": True,
    "message": "Module states retrieved.",
    "data": {m.name: m.state for m in modules},
}
