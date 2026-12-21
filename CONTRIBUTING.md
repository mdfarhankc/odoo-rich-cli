# Contributing to Odoo Rich CLI

Thanks for your interest in contributing. This is a small developer tool, so the process is straightforward.

## Getting started

1. Fork the repository on GitHub.
2. Clone your fork and create a branch off `main`:

```bash
git clone https://github.com/<your-username>/odoo-rich-cli.git
cd odoo-rich-cli
git checkout -b my-feature main
```

## Development environment

The project uses [uv](https://docs.astral.sh/uv/).

```bash
uv sync --group dev
```

orc does not need Odoo installed in its own environment: it runs `odoo-bin` with the Odoo project's Python. To try your changes against a real project:

```bash
cd /path/to/odoo-project
uv run --project /path/to/odoo-rich-cli orc doctor
```

## Checks

All of these run in CI and must pass:

```bash
uv run ruff check
uv run ruff format --check
uv run mypy
uv run pytest
```

The test suite uses a fake `odoo-bin` (see `tests/conftest.py`) that behaves like `odoo-bin shell`, so it needs neither Odoo nor PostgreSQL.

## Code guidelines

- Follow the existing structure: Typer commands in `cli/`, logic in `core/`, code that runs inside Odoo in `odoo_scripts/`.
- Files in `odoo_scripts/` run on the Odoo project's Python, which is 3.6 for Odoo 14. Keep them to Python 3.6 syntax and standard library, read inputs from `params`, and set `_result`. A test checks every script parses for the oldest supported version.
- Use only Odoo APIs that exist in every supported version (14.0 and later), and check behavior in the Odoo source for each version.
- Show text that comes from Odoo or the user with `rich.text.Text` or `rich.markup.escape`, never as raw markup.
- Add tests for new behavior.

## Pull requests

1. Keep each pull request focused on one change.
2. Write clear commit messages.
3. Describe what changed and why.

## Reporting bugs

Open an issue with:

- Steps to reproduce.
- The error message or unexpected behavior.
- The output of `orc doctor`.
- Your Odoo version, Python version and OS.

## Feature requests

Open an issue describing the use case. Discussion before implementation helps avoid wasted effort.
