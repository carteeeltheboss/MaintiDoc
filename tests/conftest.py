"""Run storage tests in a disposable schema on the real PostgreSQL server."""

from uuid import uuid4

import pytest
from psycopg import sql

from maintidoc.db import connect, migrate


@pytest.fixture
def database():
    schema = sql.Identifier(f"test_{uuid4().hex}")
    with connect() as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        conn.commit()
        try:
            conn.execute(sql.SQL("SET search_path TO {}, public").format(schema))
            conn.commit()
            migrate(conn)
            yield conn, schema
        finally:
            conn.close()
            with connect() as cleanup:
                cleanup.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
