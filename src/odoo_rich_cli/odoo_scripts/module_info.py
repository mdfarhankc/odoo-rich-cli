module = env["ir.module.module"].search([("name", "=", params["module"])], limit=1)
if not module:
    raise Exception("Module '%s' not found in the database." % params["module"])

dependents = env["ir.module.module.dependency"].search([("name", "=", module.name)])
_result = {
    "ok": True,
    "message": "Module info retrieved.",
    "data": {
        "name": module.shortdesc or module.name,
        "technical_name": module.name,
        "state": module.state,
        "version": module.installed_version or module.latest_version or "",
        "author": module.author or "",
        "summary": module.summary or "",
        "dependencies": sorted(module.dependencies_id.mapped("name")),
        "reverse_dependencies": sorted(set(dependents.mapped("module_id.name"))),
    },
}
