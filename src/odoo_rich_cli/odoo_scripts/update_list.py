counts = env["ir.module.module"].update_list()
env.cr.commit()
if isinstance(counts, (list, tuple)) and len(counts) == 2:
    message = "Module list updated: %d updated, %d added." % (counts[0], counts[1])
else:
    message = "Module list updated."
_result = {"ok": True, "message": message}
