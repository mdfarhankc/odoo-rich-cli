import socket

import pytest

from odoo_rich_cli.core.diagnostics import database_checks, port_check, wkhtmltopdf_check


def test_database_version_matches() -> None:
    rows = database_checks({"postgres": "130023", "db_version": "14.0.1.3"}, "db", 14)
    assert rows[-1] == ("Database version", True, "14.0 (db)")


def test_database_from_other_series_needs_migration() -> None:
    rows = database_checks({"postgres": "130023", "db_version": "14.0.1.3"}, "db", 16)
    assert rows[-1][1] is False
    assert "is 14.0, code is 16.0 (needs migration)" in rows[-1][2]


def test_database_unreachable_and_not_odoo() -> None:
    assert database_checks({"error": "refused"}, "db", 17) == [("PostgreSQL", False, "refused")]
    missing = database_checks({"postgres": "1", "db_error": 'database "x" does not exist'}, "x", 17)
    assert missing[-1][1] is False
    empty = database_checks({"postgres": "1", "db_version": None}, "x", 17)
    assert empty[-1][1] is None


def test_no_database_skips_version_check() -> None:
    assert [r[0] for r in database_checks({"postgres": "1"}, "", 17)] == ["PostgreSQL"]


@pytest.mark.parametrize(
    ("path", "output", "odoo", "status", "text"),
    [
        (None, "", 17, None, "PDF reports will not work"),
        ("/bin/w", "wkhtmltopdf 0.11.0 RC1", 17, False, "needs 0.12.0"),
        ("/bin/w", "wkhtmltopdf 0.12.6 (with patched qt)", 19, True, "patched qt"),
        ("/bin/w", "wkhtmltopdf 0.12.6", 19, None, "not the patched-Qt build"),
        ("/bin/w", "wkhtmltopdf 0.12.6", 17, True, "0.12.6 at"),
        ("/bin/w", "garbage", 17, None, "could not read version"),
    ],
)
def test_wkhtmltopdf(
    path: str | None, output: str, odoo: int, status: bool | None, text: str
) -> None:
    _, passed, detail = wkhtmltopdf_check(path, output, odoo)
    assert passed is status
    assert text in detail


def test_port_in_use_and_free() -> None:
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        port = server.getsockname()[1]
        assert port_check(port)[1] is None
    assert port_check(port)[1] is True
