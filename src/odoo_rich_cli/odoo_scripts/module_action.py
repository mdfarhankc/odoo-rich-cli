names = params["modules"]
action = params["action"]

modules = env["ir.module.module"].search([("name", "in", names)])
missing = sorted(set(names) - set(modules.mapped("name")))
if missing:
    raise Exception(
        "Module(s) not found: %s. Run 'orc module update-list' if they were just added."
        % ", ".join(missing)
    )

if action == "install":
    blocked = modules.filtered(lambda m: m.state == "uninstallable")
    if blocked:
        raise Exception("Not installable: %s." % ", ".join(blocked.mapped("name")))
    todo = modules.filtered(lambda m: m.state != "installed")
else:
    not_installed = modules.filtered(lambda m: m.state != "installed")
    if not_installed:
        raise Exception(
            "Not installed, cannot %s: %s." % (action, ", ".join(not_installed.mapped("name")))
        )
    todo = modules

# Read names before acting: the button_immediate_* methods reload the registry.
done = sorted(todo.mapped("name"))
skipped = sorted(set(names) - set(done))

if todo:
    if action == "install":
        todo.button_immediate_install()
    elif action == "upgrade":
        todo.button_immediate_upgrade()
    elif action == "uninstall":
        todo.button_immediate_uninstall()
    else:
        raise Exception("Unknown action: %s" % action)
    env.cr.commit()

verb = {"install": "installed", "upgrade": "upgraded", "uninstall": "uninstalled"}[action]
message = "%s %s." % (", ".join(done), verb) if done else "Nothing to do."
if skipped:
    message += " Already installed: %s." % ", ".join(skipped)
_result = {"ok": True, "message": message}
