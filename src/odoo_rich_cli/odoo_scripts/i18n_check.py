from odoo.modules import get_module_path

names = params["modules"]
data = {"modules": {}, "langs": []}

if names:
    modules = env["ir.module.module"].search([("name", "in", names)])
    states = {m.name: m.state for m in modules}
    missing = [n for n in names if n not in states]
    if missing:
        raise Exception("Module(s) not found: %s." % ", ".join(missing))
    not_installed = [n for n in names if states[n] != "installed"]
    if not_installed:
        raise Exception("Not installed, so nothing to export: %s." % ", ".join(not_installed))
    data["modules"] = {n: get_module_path(n) for n in names}

Lang = env["res.lang"].with_context(active_test=False)
for code in params["langs"]:
    lang = Lang.search(["|", ("code", "=", code), ("iso_code", "=", code)], limit=1)
    if not lang:
        raise Exception("Unknown language '%s'. Use a code such as ar_001, fr_FR or de_DE." % code)
    if params["require_active"] and not lang.active:
        raise Exception(
            "Language '%s' is not installed. Install it first: orc i18n loadlang %s"
            % (lang.code, lang.code)
        )
    data["langs"].append({"code": lang.code, "iso_code": lang.iso_code or lang.code})

_result = {"ok": True, "message": "Checked.", "data": data}
