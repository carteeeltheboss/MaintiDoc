import pytest
from psycopg.errors import ForeignKeyViolation
from uuid import uuid4

from maintidoc.db import connect, migrate
from maintidoc.embeddings import FixtureImageEmbedder, FixtureTextEmbedder
from maintidoc.vectors import register_profile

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
    recorded = {row["filename"] for row in conn.execute("SELECT filename FROM schema_migrations")}
    assert recorded == {"001_initial.sql", "002_revision_profile_modalities.sql", "003_maintenance_demo.sql"}
    assert conn.execute("SELECT '[1,0]'::vector <=> '[1,1]'::vector AS distance").fetchone()[
        "distance"
    ] == pytest.approx(1 - 2 ** -0.5)
    tables = conn.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname = current_schema()"
    ).fetchall()
    assert {"text_embeddings", "image_embeddings", "documents", "document_revisions", "content_items",
            "embedding_profiles"} <= {row["tablename"] for row in tables}


def test_revision_rejects_swapped_modalities_before_embedding_insert(database):
    conn, _ = database
    text, image = FixtureTextEmbedder().profile, FixtureImageEmbedder().profile
    document = uuid4()
    with conn.transaction():
        register_profile(conn, text)
        register_profile(conn, image)
        conn.execute("INSERT INTO documents (id, source_key) VALUES (%s, 'test-source')", (document,))
        with pytest.raises(ForeignKeyViolation), conn.transaction():
            conn.execute("""
                INSERT INTO document_revisions (
                    id, document_id, content_sha256, pipeline_fingerprint, source_name, source_pdf,
                    page_count, synthetic, text_profile_id, image_profile_id)
                VALUES (%s, %s, %s, %s, 'test.pdf', %s, 1, true, %s, %s)
            """, (uuid4(), document, "a" * 64, "b" * 64, b"fixture", image.id, text.id))
