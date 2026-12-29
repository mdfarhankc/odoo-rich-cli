user = (
    env["res.users"]
    .with_context(active_test=False)
    .search([("login", "=", params["login"])], limit=1)
)
if not user:
    raise Exception("User '%s' not found." % params["login"])
user.password = params["password"]
env.cr.commit()
_result = {"ok": True, "message": "Password for '%s' reset." % user.login}
