# Release Notes

## 0.1.0 (Unreleased)

First release. A command-line tool for everyday Odoo development on Odoo 14 and later.

### Commands

- **Server**: `run` (extra flags pass through to odoo-bin; reports a port already in use), `shell` (interactive odoo-bin shell).
- **Modules**: `module install|upgrade|uninstall` with several modules per call, `module info`, `module list`, `module outdated`, `module upgrade --outdated`, `module update-list`. Names and states are checked before anything changes; installs and upgrades run `odoo-bin -i/-u`.
- **Tests**: `test` runs `--test-enable --stop-after-init` for the given modules, with `--tags` and `--install`, and returns odoo-bin's exit code.
- **Databases**: `db list|backup|restore|duplicate|drop`, using Odoo's own database service. `backup --no-filestore`, `restore --safe` (neutralized copy, also on 14/15). Respects `list_db`; refuses to drop the connected database.
- **Scheduled actions**: `cron list|toggle|off`. `off` reports the IDs it disabled.
- **Maintenance**: `assets clear` (only compiled bundles, never website editor customizations), `user reset-password` (hidden prompt).
- **Development**: `exec` (run a script in odoo-bin shell, `--param key=value`, traceback on failure), `scaffold` (wraps `odoo-bin scaffold`, validates the name).
- **Code quality**: `fmt` (ruff format, Python target matched to the Odoo version), `lint` (pylint-odoo for the detected version), `init --pre-commit` (`ruff.toml` and `.pre-commit-config.yaml`). Tools run through `uvx` at pinned versions.
- **Diagnostics**: `doctor` checks the project, Odoo version, Python, odoo.conf, addons paths, PostgreSQL, that the database matches the code's Odoo version, wkhtmltopdf (PATH and `bin_path`, version, patched Qt on 19+), the HTTP port and uv.
- **Translations**: `i18n export` (to the module's `i18n/` folder by default, or the `.pot` template), `i18n import`, `i18n loadlang`, using the right mechanism for each Odoo version (19.0 replaced the old options with `odoo-bin i18n`).
- **Neutralize**: `db neutralize` for restored production copies (Odoo 16+), with confirmation.
- **Docker**: a `[docker]` section in `.orc.toml` runs every command in a Docker Compose service through the image entrypoint; files are copied in and out for backups, restores and exports.
- **Setup detection**: `init` finds the Odoo virtualenv (inside or next to the project), the database, or the compose service, and writes `.orc.toml`; `--print` previews it.
- **JSON**: `--json` on `module list`, `module info`, `cron list`, `db list` and `doctor`.
- **Plain output**: one line per result, errors as `Error: ...` on stderr, borderless tables for lists, plain `--help`. `orc` with no command lists the commands.

### Project handling

- Tab completion for module names and project commands (`orc --install-completion`), read from disk without starting Odoo.
- `.orc.toml` problems are all reported at once, with the key they belong to.
- Project commands: `[commands]` in `.orc.toml` names an orc command line, run with `orc -C NAME`.
- `.orc.toml` project settings (config, database, odoo-bin location, Python, custom addons), found from any subfolder.
- odoo-bin runs under the project's own Python: `.orc.toml`, then `$VIRTUAL_ENV`, then `./.venv` or `./venv`, then orc's own Python if it has Odoo's dependencies. orc can be installed once with `uv tool install` and used with every project, including Odoo 14 on Python 3.6 to 3.8.
- `-c` and `-d` work before or after the command name.
- Odoo version detected from `odoo/release.py`.

### Reliability

- Inputs reach Odoo as JSON data, never formatted into code.
- Scripts in odoo-bin shell run unmodified; results that are not JSON serializable are converted or reported clearly.
- UTF-8 for all odoo-bin I/O, including on Windows.
- No timeouts that could stop a module install halfway; Ctrl+C stops a command.
- Odoo messages are shown as plain text, never interpreted as Rich markup.

### Packaging

- Python 3.11+. Dependencies: `pydantic >= 2.12`, `rich >= 15`, `typer >= 0.30`.
- Fully typed (`py.typed`, `mypy --strict`). CI on Linux, macOS and Windows with Python 3.11 to 3.15.
