# Imports file content (not a path): Odoo 14's --i18n-import only accepts files inside the
# addons paths, and in Docker the host file is not visible to Odoo anyway.
import base64
import io


class _Upload(io.BytesIO):
    # The PO reader reads `.name`; a name not ending in .po skips its .pot lookup.
    name = "<orc import>"


fileobj = _Upload(base64.b64decode(params["content"]))
try:
    from odoo.tools.translate import TranslationImporter  # 16.0 and later
except ImportError:
    TranslationImporter = None

if TranslationImporter is not None:
    importer = TranslationImporter(env.cr)
    importer.load(fileobj, params["format"], params["lang"])
    importer.save(overwrite=params["overwrite"])
else:
    from odoo.tools.translate import trans_load_data

    trans_load_data(
        env.cr, fileobj, params["format"], params["lang"], overwrite=params["overwrite"]
    )
env.cr.commit()
_result = {"ok": True, "message": "Imported."}
