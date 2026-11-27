import pytest

from maintidoc.db import connect, migrate

pytestmark = pytest.mark.integration


def test_postgresql_and_vector_extension_available():
    with connect() as conn:
        version = conn.execute("SHOW server_version_num").fetchone()
        extension = conn.execute(
            "SELECT default_version FROM pg_available_extensions WHERE name = 'vector'"
        ).fetchone()
    assert int(version["server_version_num"]) >= 170000
    assert extension is not None


def test_migration_creates_separate_embeddings_and_replays(database):
    conn, _ = database
    migrate(conn)
    assert conn.execute("SELECT count(*) AS n FROM schema_migrations").fetchone()["n"] == 1
    assert conn.execute("SELECT '[1,0]'::vector <=> '[1,1]'::vector AS distance").fetchone()[
        "distance"
    ] == pytest.approx(1 - 2 ** -0.5)
    tables = conn.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname = current_schema()"
    ).fetchall()
    assert {"text_embeddings", "image_embeddings", "documents", "document_revisions", "content_items",
            "embedding_profiles"} <= {row["tablename"] for row in tables}
