# odoo-bin has no option to uninstall, so this uses the same method as the Apps screen.
names = params["modules"]
modules = env["ir.module.module"].search([("name", "in", names)])
missing = sorted(set(names) - set(modules.mapped("name")))
if missing:
    raise Exception("Module(s) not found: %s." % ", ".join(missing))
not_installed = modules.filtered(lambda m: m.state != "installed")
if not_installed:
    raise Exception(
        "Not installed, cannot uninstall: %s." % ", ".join(not_installed.mapped("name"))
    )

done = ", ".join(sorted(modules.mapped("name")))
try:
    modules.button_immediate_uninstall()
except Exception as e:
    message = e.args[0] if e.args and isinstance(e.args[0], str) else str(e)
    raise Exception(
        "%s\nOdoo commits each module as it goes, so some may already be uninstalled; "
        "check with 'orc module list'." % message
    ) from e
env.cr.commit()
_result = {"ok": True, "message": "%s uninstalled." % done}
