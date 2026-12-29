# Odoo Rich CLI

A command-line tool for everyday Odoo development: run the server, manage modules, databases and translations, run tests, and keep code formatted, without writing ORM scripts in `odoo-bin shell`. Works with local checkouts and with Odoo in Docker.

Works with **Odoo 14 and later**. orc itself needs **Python 3.11+**, but it runs `odoo-bin` with each project's own Python, so Odoo 14 projects on Python 3.6 to 3.8 work too.

The command is **`orc`**. Install it once and run it from any Odoo project.

## Installation

Install orc as a standalone tool, separate from your Odoo virtualenvs:

```bash
uv tool install odoo-rich-cli
# or
pipx install odoo-rich-cli
```

Turn on tab completion for your shell (PowerShell, bash, zsh or fish), then open a new terminal:

```bash
orc --install-completion
```

TAB then completes commands, options, module names (`orc module upgrade cat<TAB>`) and your [project commands](#project-commands) (`orc -C <TAB>`).

Try it without installing:

```bash
uvx odoo-rich-cli --help
```

## Quick start

```bash
cd ~/projects/my-odoo        # the folder with odoo-bin (or a compose file)
orc init                     # detect the Python env, database or Docker service
orc doctor                   # check that everything works
orc module install sale      # run any command; `orc` alone lists them
```

## Commands

| Command | Description |
|---|---|
| `orc run [odoo-bin args]` | Start the server; extra arguments go to odoo-bin |
| `orc -C NAME` | Run a [project command](#project-commands) from `.orc.toml` |
| `orc shell` | Interactive `odoo-bin shell` on the configured database |
| `orc exec FILE [--param KEY=VALUE]` | Run a Python script inside odoo-bin shell |
| `orc test MODULE... [--tags T] [--install]` | Run module tests |
| `orc scaffold NAME [--path P] [--template T]` | Create a module with `odoo-bin scaffold` |
| `orc doctor [--json]` | Check Python, odoo.conf, PostgreSQL, database version, wkhtmltopdf, port |
| `orc module install\|upgrade\|uninstall MODULE...` | Change modules (several at once) |
| `orc module info MODULE [--json]` | State, version, dependencies, dependents |
| `orc module list [--installed\|--uninstalled] [--json]` | List modules |
| `orc module outdated [--json]` | Modules whose version on disk is newer than in the database |
| `orc module upgrade --outdated` | Upgrade all of those |
| `orc module update-list` | Refresh the module list from the addons paths |
| `orc db list [--json]` | Databases on the server |
| `orc db backup NAME [-o FILE] [--no-filestore]` | Back up a database, with or without its filestore |
| `orc db restore NAME FILE [--copy\|--safe]` | Restore a backup; `--safe` also neutralizes the copy |
| `orc db duplicate SOURCE TARGET` | Copy a database |
| `orc db neutralize NAME [-y]` | Make a production copy safe (Odoo 16+, asks first) |
| `orc db drop NAME [-y]` | Drop a database (asks first) |
| `orc cron list [--json]` | All scheduled actions |
| `orc cron toggle ID` | Switch one scheduled action on or off |
| `orc cron off` | Disable every active scheduled action |
| `orc user reset-password [-u LOGIN]` | Set a password (prompted, hidden) |
| `orc assets clear` | Delete compiled CSS/JS bundles |
| `orc i18n export MODULE... [-l LANG] [-o FILE]` | Export a `.po` file, or the `.pot` template |
| `orc i18n import FILE -l LANG [--overwrite]` | Import a `.po`/`.csv` file into the database |
| `orc i18n loadlang LANG...` | Install languages |
| `orc fmt [MODULE\|PATH...] [--check]` | Format Python code with ruff |
| `orc lint [MODULE\|PATH...]` | Odoo-specific checks with pylint-odoo |
| `orc init [--print] [--python PATH] [--pre-commit DIR]` | Detect the setup and write `.orc.toml` |

Every command accepts `-c/--config` and `-d/--database`, either before or after the command name: `orc -d staging module list` and `orc module list -d staging` are the same.

`--json` prints the result as UTF-8 JSON on stdout and nothing else; errors stay on stderr with a non-zero exit code, so scripts can rely on both.

## Usage

### Server and shell

```bash
orc run                               # config and database from odoo.conf
orc run --dev all -u sale             # odoo-bin flags pass through
orc run -- --workers=0                # use -- for flags orc would otherwise read
orc shell                             # interactive shell with env ready
```

### Modules

```bash
orc module install sale stock         # one Odoo start for both
orc module upgrade my_module
orc module outdated                   # what needs upgrading after a git pull
orc module upgrade --outdated
orc module uninstall my_module
orc module info sale
orc module list --installed
orc module update-list                # after adding a new module to the addons path
```

Installs and upgrades run `odoo-bin -i/-u ... --stop-after-init`, so new columns are created before any code uses them. `outdated` relies on the version in each manifest being raised when a module changes.

orc checks module names and states before changing anything: unknown names, modules that are not installable, and upgrades of modules that are not installed fail with a clear message instead of silently doing nothing.

### Tests

```bash
orc test my_module                    # -u my_module --test-enable --stop-after-init
orc test my_module --tags /my_module  # passed to --test-tags
orc test new_module --install         # install it first, then test
```

The exit code is odoo-bin's, so `orc test` works in CI.

### Databases

```bash
orc db list
orc db backup my_db                   # ./my_db-<timestamp>.zip
orc db backup my_db -o /backups/my_db.zip
orc db backup my_db --no-filestore    # .dump, no attachments: smaller and faster
orc db restore my_copy /backups/my_db.zip --copy
orc db restore my_copy /backups/my_db.zip --safe   # copy, then disable mail, crons, payments
orc db duplicate prod_copy staging
orc db drop scratch -y
```

These use Odoo's own database service, so they need `list_db` enabled in odoo.conf (the default). orc refuses to drop the database it is connected to.

After restoring a production copy, make it safe (Odoo 16 and later):

```bash
orc db neutralize my_copy             # disables outgoing mail, crons and payment providers
```

Odoo 14 and 15 have no neutralize; orc says so and points to `orc cron off`. `db restore --safe` works there too: orc applies the main rules of Odoo 16's neutralize itself and lists what it changed.

### Scheduled actions

```bash
orc cron list
orc cron toggle 42
orc cron off                          # e.g. right after restoring a production copy
```

`cron off` prints the IDs it disabled, so you can switch individual ones back on with `cron toggle`. There is no "enable all": many crons ship inactive on purpose.

### Translations

```bash
orc i18n loadlang ar_001                 # install Arabic
orc i18n export my_module -l ar_001      # writes my_module/i18n/ar.po
orc i18n export my_module                # writes my_module/i18n/my_module.pot
orc i18n export my_module -l ar_001 -o /tmp/ar.po
orc i18n import /tmp/ar.po -l ar_001 --overwrite
```

- Export checks first that the modules and the language are installed, and fails with the fix instead of writing an empty file.
- Files are named the way Odoo names them (`<iso code>.po`, `<module>.pot`) and replace existing ones, as Odoo does.
- orc uses the right mechanism per version: the `--i18n-export`/`--load-language` options up to 18.0, and the `odoo-bin i18n` command from 19.0. Import goes through Odoo's translation importer for every version, so the file can be anywhere.

### Scripts

```bash
orc exec fix_data.py
```

The script runs inside `odoo-bin shell` with `env` available. Values given with `--param partner_id=42` are in `params["partner_id"]`. Call `env.cr.commit()` to keep changes. Set `_result` to report back:

```python
partners = env["res.partner"].search([("email", "=", False)])
_result = {"ok": True, "message": f"{len(partners)} partners without email"}
```

### Code formatting and linting

```bash
orc fmt my_module                     # format one module
orc fmt                               # format all custom_addons from .orc.toml
orc fmt --check                       # report only, for CI
orc lint my_module
```

- `fmt` runs `ruff format` only. It never runs ruff's lint fixes, because those sort and remove imports, and import order in an Odoo module's `__init__.py` can matter. The Python target matches your Odoo version (py37 for 14 to 16, py310 for 17+), unless your repository has its own ruff config.
- `lint` runs [pylint-odoo](https://github.com/OCA/pylint-odoo) with only its Odoo checks, for your Odoo version. The OCA-only rules (OCA author, README.rst) are off.
- Both run through `uvx` at pinned versions, so they need [uv](https://docs.astral.sh/uv/) but add nothing to your environments.
- orc never guesses which code to format: give modules or paths, or list `custom_addons` in `.orc.toml`. Odoo core and Enterprise code are never touched.

To run the same checks on every commit:

```bash
orc init --pre-commit custom_addons   # writes ruff.toml and .pre-commit-config.yaml there
cd custom_addons && pre-commit install
```

The first `orc fmt` on an existing project changes many files. Commit it on its own and add that commit to `.git-blame-ignore-revs` so `git blame` stays useful.

## Project settings: `.orc.toml`

Optional. Put it in the project root; orc finds it from any subfolder. `orc init` writes one for you:

- Local projects: it finds the virtualenv inside the project or next to it (for example `../venv14`), checks it has `psycopg2` and a Python the Odoo version supports, and fills in the database when the server has exactly one.
- Docker projects: it reads the compose file and picks the service running an Odoo image.
- `orc init --print` shows what it detected without writing. It never overwrites an existing file.

```toml
config = "odoo.conf"                 # path to odoo.conf
database = "my_db"                   # default database
odoo_bin = "odoo/odoo-bin"           # when Odoo lives in a subfolder
python = ".venv"                     # a venv folder or a python executable
custom_addons = ["custom_addons"]    # what fmt and lint work on

[commands]                           # keep tables last in the file
uc = "module upgrade catering"
```

`custom_addons` takes folders of modules or single modules. If your addons folder also holds modules you did not write, list your own (`["custom/sales_ext", "custom/pos_ext"]`) so `orc fmt` never touches the others.

All paths are relative to the file. Values are used in this order: command-line flag, `.orc.toml`, `odoo.conf`.

### Project commands

Give the commands you repeat in a project a short name, and share them with your team through `.orc.toml`:

```toml
[commands]
uc = "module upgrade catering"
tc = "test catering --tags /catering"
fresh = "-d staging module upgrade --outdated"
```

```bash
orc -C uc                    # orc module upgrade catering
orc -C uc -d staging         # anything after the name is added to the command
```

- orc prints the full command before running it (on stderr, so `--json` output stays clean).
- A command is one orc command line, with or without the leading `orc`. It cannot run other programs or another project command.
- Mind the case: `-C` is a project command, `-c` is the odoo.conf path. If you mix them up, orc suggests the right one.
- Relative paths in a command, such as a script for `exec`, are resolved from the folder you run it in.

### Odoo in Docker

```toml
database = "my_db"

[docker]
service = "odoo"                          # compose service running Odoo
compose_files = ["docker-compose.yml"]    # optional, passed as -f
command = ["/entrypoint.sh", "odoo"]      # optional; the default suits the official image
config = "/etc/odoo/odoo.conf"            # optional; path inside the container
```

- Commands run with `docker compose exec` in that service, through the image's entrypoint so the database connection settings are the same as the server's.
- Backups, restores and translation exports are copied between the container and your machine automatically.
- `orc run` becomes `docker compose up SERVICE`; `orc scaffold` needs a local checkout.
- `fmt` and `lint` run on your machine, on the folders listed in `custom_addons`.

### Which Python runs odoo-bin

1. `python` from `.orc.toml`
2. The active virtualenv (`$VIRTUAL_ENV`)
3. `./.venv` or `./venv` in the project
4. orc's own Python, only if it can import `psycopg2` (orc installed inside the Odoo venv)

`orc doctor` shows which one was picked and why.

## How it works

Most commands pipe a small script into `odoo-bin shell -c <conf> -d <db> --no-http`, using the project's Python, and read a JSON result line back. Inputs are passed as JSON data, never formatted into code, so names with quotes or non-ASCII characters are safe. The scripts live in `src/odoo_rich_cli/odoo_scripts/` and are written to run on Python 3.6 (Odoo 14).

Module installs and upgrades are the exception: they use `odoo-bin -i/-u`. The checks around them, and the database commands, query PostgreSQL without loading Odoo's models, so they also work right after a code update, when the database does not have the new columns yet. Other commands need an upgraded database and say so.

`run`, `shell`, `test` and `scaffold` call `odoo-bin` directly with your terminal attached. In Docker mode every command goes through `docker compose exec` instead; nothing else changes.

## Development

```bash
uv sync --group dev
uv run ruff check
uv run ruff format --check
uv run mypy
uv run pytest
```

The tests include a fake `odoo-bin` that behaves like the real `odoo-bin shell`, so the full subprocess path runs in CI without Odoo or PostgreSQL.

```
src/odoo_rich_cli/
├── cli/              Typer commands, one module per group
├── core/
│   ├── project.py    project discovery, .orc.toml, Odoo version, Python selection
│   ├── settings.py   .orc.toml schema (Pydantic)
│   ├── odoo_conf.py  odoo.conf parsing
│   ├── backend.py    where Odoo runs: local checkout or Docker Compose service
│   ├── context.py    resolves config, database and backend for a command
│   ├── process.py    runs other programs, captured or in the terminal
│   ├── runner.py     runs scripts in odoo-bin shell and odoo-bin itself
│   ├── operations.py one function per Odoo operation
│   ├── diagnostics.py  the checks behind `orc doctor`
│   ├── i18n.py       translation arguments per Odoo version
│   ├── project_commands.py  expands `orc -C NAME`
│   └── setup.py      what `orc init` detects
├── odoo_scripts/     scripts executed inside odoo-bin shell (Python 3.6 compatible)
└── ui.py             terminal output (plain lines and tables)
```

## Changelog

See [release-notes.md](release-notes.md).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT, see [LICENSE](LICENSE).
