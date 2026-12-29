# Odoo 14/15 have no neutralize; this mirrors the rules of 16.0's data/neutralize.sql files
# for the models that exist. Runs on the restored copy.
done = []

servers = env["ir.mail_server"].sudo().with_context(active_test=False).search([])
servers.write({"active": False})
# Without an active server Odoo falls back to the SMTP settings in odoo.conf; 16.0 inserts
# this unreachable server for the same reason.
env["ir.mail_server"].sudo().create(
    {
        "name": "neutralization - disable emails",
        "smtp_host": "invalid",
        "smtp_port": 1025,
        "smtp_encryption": "none",
    }
)
done.append("%d outgoing mail server(s) disabled, dummy server added" % len(servers))

keep = env.ref("base.autovacuum_job", raise_if_not_found=False)
crons = env["ir.cron"].sudo().search([("active", "=", True)])
if keep:
    crons -= keep
crons.write({"active": False})
done.append("%d cron(s) disabled" % len(crons))

if "mail.template" in env:
    templates = (
        env["mail.template"]
        .sudo()
        .with_context(active_test=False)
        .search([("mail_server_id", "!=", False)])
    )
    templates.write({"mail_server_id": False})
    done.append("%d mail template server(s) cleared" % len(templates))

if "fetchmail.server" in env:
    incoming = (
        env["fetchmail.server"]
        .sudo()
        .with_context(active_test=False)
        .search([("active", "=", True)])
    )
    incoming.write({"active": False})
    done.append("%d incoming mail server(s) disabled" % len(incoming))

if "payment.acquirer" in env:
    acquirers = env["payment.acquirer"].sudo().search([("state", "not in", ("test", "disabled"))])
    acquirers.write({"state": "disabled"})
    done.append("%d payment acquirer(s) disabled" % len(acquirers))

if "website" in env:
    websites = env["website"].sudo().search([("domain", "!=", False)])
    websites.write({"domain": False})
    done.append("%d website domain(s) cleared" % len(websites))

env.cr.commit()
_result = {"ok": True, "message": "; ".join(done) + "."}
