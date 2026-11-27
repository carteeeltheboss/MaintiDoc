import pytest

from maintidoc.db import connect

pytestmark = pytest.mark.integration


def test_postgresql_and_vector_extension_available():
    with connect() as conn:
        version = conn.execute("SHOW server_version_num").fetchone()
        extension = conn.execute(
            "SELECT default_version FROM pg_available_extensions WHERE name = 'vector'"
        ).fetchone()
    assert int(version["server_version_num"]) >= 170000
    assert extension is not None
