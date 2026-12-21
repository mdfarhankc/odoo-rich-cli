from odoo import SUPERUSER_ID

# Compiled bundles: created by the superuser, public, attached to ir.ui.view, served from
# /web/content/ (14.0) or /web/assets/ (16.0+). Website editor customizations set none of these.
assets = (
    env["ir.attachment"]
    .sudo()
    .search(
        [
            ("res_model", "=", "ir.ui.view"),
            ("public", "=", True),
            ("create_uid", "=", SUPERUSER_ID),
            "|",
            ("name", "=like", "%.js"),
            ("name", "=like", "%.css"),
            "|",
            ("url", "=like", "/web/content/%"),
            ("url", "=like", "/web/assets/%"),
        ]
    )
)
count = len(assets)
if count:
    assets.unlink()
    env.cr.commit()
_result = {"ok": True, "message": "%d compiled asset bundle(s) deleted." % count}
