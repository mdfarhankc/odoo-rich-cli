# Odoo Rich CLI

A Rich-powered CLI for everyday Odoo development: run the server, manage modules and databases, run tests, and keep code formatted, without writing ORM scripts in `odoo-bin shell`.

Works with **Odoo 14 and later**. orc itself needs **Python 3.11+**, but it runs `odoo-bin` with each project's own Python, so Odoo 14 projects on Python 3.6 to 3.8 work too.

The command is **`orc`**. Install it once and run it from any Odoo project.

## Installation

Install orc as a standalone tool, separate from your Odoo virtualenvs:

```bash
uv tool install odoo-rich-cli
# or
pipx install odoo-rich-cli
```

Try it without installing:

```bash
uvx odoo-rich-cli --help
```

## Quick start

```bash
cd ~/projects/my-odoo        # the folder with odoo-bin and odoo.conf
orc doctor                   # check that orc finds everything
orc                          # interactive menu
orc module install sale      # or run any command directly
```

## Commands

| Command | Description |
|---|---|
| `orc` | Interactive menu |
| `orc run [odoo-bin args]` | Start the server; extra arguments go to odoo-bin |
| `orc shell` | Interactive `odoo-bin shell` on the configured database |
| `orc exec FILE` | Run a Python script inside odoo-bin shell |
| `orc test MODULE... [--tags T] [--install]` | Run module tests |
| `orc scaffold NAME [--path P] [--template T]` | Create a module with `odoo-bin scaffold` |
| `orc doctor` | Check the project, Python, odoo.conf and PostgreSQL |
| `orc module install\|upgrade\|uninstall MODULE...` | Change modules (several at once) |
| `orc module info MODULE` | State, version, dependencies, dependents |
| `orc module list [--installed\|--uninstalled]` | List modules |
| `orc module update-list` | Refresh the module list from the addons paths |
| `orc db list` | Databases on the server |
| `orc db backup NAME [-o FILE]` | Back up a database with its filestore |
| `orc db restore NAME FILE [--copy]` | Restore a backup |
| `orc db duplicate SOURCE TARGET` | Copy a database |
| `orc db drop NAME [-y]` | Drop a database (asks first) |
| `orc cron list` | All scheduled actions |
| `orc cron toggle ID` | Switch one scheduled action on or off |
| `orc cron off` | Disable every active scheduled action |
| `orc user reset-password [-u LOGIN]` | Set a password (prompted, hidden) |
| `orc assets clear` | Delete compiled CSS/JS bundles |
| `orc fmt [MODULE\|PATH...] [--check]` | Format Python code with ruff |
| `orc lint [MODULE\|PATH...]` | Odoo-specific checks with pylint-odoo |
| `orc init [--pre-commit DIR]` | Create `.orc.toml`, optionally ruff and pre-commit config |

Every command accepts `-c/--config` and `-d/--database`, either before or after the command name: `orc -d staging module list` and `orc module list -d staging` are the same.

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
orc module uninstall my_module
orc module info sale
orc module list --installed
orc module update-list                # after adding a new module to the addons path
```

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
orc db restore my_copy /backups/my_db.zip --copy
orc db duplicate prod_copy staging
orc db drop scratch -y
```

These use Odoo's own database service, so they need `list_db` enabled in odoo.conf (the default). orc refuses to drop the database it is connected to.

### Scheduled actions

```bash
orc cron list
orc cron toggle 42
orc cron off                          # e.g. right after restoring a production copy
```

`cron off` prints the IDs it disabled, so you can switch individual ones back on with `cron toggle`. There is no "enable all": many crons ship inactive on purpose.

### Scripts

```bash
orc exec fix_data.py
```

The script runs inside `odoo-bin shell` with `env` available. Call `env.cr.commit()` to keep changes. Set `_result` to report back:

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

Optional. Put it in the project root (`orc init` creates one). orc finds it from any subfolder.

```toml
config = "odoo.conf"                 # path to odoo.conf
database = "my_db"                   # default database
odoo_bin = "odoo/odoo-bin"           # when Odoo lives in a subfolder
python = ".venv"                     # a venv folder or a python executable
custom_addons = ["custom_addons"]    # what fmt and lint work on
```

All paths are relative to the file. Values are used in this order: command-line flag, `.orc.toml`, `odoo.conf`.

### Which Python runs odoo-bin

1. `python` from `.orc.toml`
2. The active virtualenv (`$VIRTUAL_ENV`)
3. `./.venv` or `./venv` in the project
4. orc's own Python, only if it can import `psycopg2` (orc installed inside the Odoo venv)

`orc doctor` shows which one was picked and why.

## How it works

Most commands pipe a small script into `odoo-bin shell -c <conf> -d <db> --no-http`, using the project's Python, and read a JSON result line back. Inputs are passed as JSON data, never formatted into code, so names with quotes or non-ASCII characters are safe. The scripts live in `src/odoo_rich_cli/odoo_scripts/` and are written to run on Python 3.6 (Odoo 14).

`run`, `shell`, `test` and `scaffold` call `odoo-bin` directly with your terminal attached.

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
│   ├── odoo_conf.py  odoo.conf parsing
│   ├── context.py    resolves config, database and Python for a command
│   ├── runner.py     runs scripts in odoo-bin shell and odoo-bin itself
│   └── operations.py one function per Odoo operation
├── odoo_scripts/     scripts executed inside odoo-bin shell (Python 3.6 compatible)
├── menu.py           interactive menu, built on the CLI commands
└── ui.py             Rich output
```

## Changelog

See [release-notes.md](release-notes.md).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT, see [LICENSE](LICENSE).
