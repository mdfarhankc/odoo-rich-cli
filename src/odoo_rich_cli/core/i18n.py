"""odoo-bin arguments for translations; the CLI changed in Odoo 19.

14.0 to 18.0: --i18n-export / --load-language options on the server command,
which run and exit. 19.0 removed them in favour of `odoo-bin i18n export|loadlang`.
Import goes through the shell instead (see odoo_scripts/i18n_import.py).
"""

from collections.abc import Sequence

I18N_COMMAND_SINCE = 19


def uses_i18n_command(version: int) -> bool:
    return version >= I18N_COMMAND_SINCE


def export_args(
    version: int, config: Sequence[str], database: str, module: str, lang: str | None, output: str
) -> list[str]:
    """Export one module to `output`. lang=None exports the template."""
    if uses_i18n_command(version):
        return [
            "i18n", "export", *config, "-d", database,
            *(["-l", lang] if lang else []),
            "-o", output, module,
        ]  # fmt: skip
    return [
        *config, "-d", database, "--no-http",
        f"--i18n-export={output}", f"--modules={module}",
        *(["-l", lang] if lang else []),
    ]  # fmt: skip


def loadlang_args(
    version: int, config: Sequence[str], database: str, langs: Sequence[str]
) -> list[str]:
    if uses_i18n_command(version):
        return ["i18n", "loadlang", *config, "-d", database, "-l", *langs]
    return [
        *config, "-d", database, "--no-http",
        f"--load-language={','.join(langs)}", "--stop-after-init",
    ]  # fmt: skip


def export_suffix(version: int, lang: str | None) -> str:
    # 14.0 has no "pot" format; a .po export without a language is the template.
    return ".pot" if lang is None and uses_i18n_command(version) else ".po"


def export_filename(module: str, iso_code: str | None) -> str:
    """Odoo's own naming: <iso_code>.po, or <module>.pot for the template."""
    return f"{iso_code}.po" if iso_code else f"{module}.pot"
