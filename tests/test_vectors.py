from uuid import uuid4

import pytest
from psycopg.errors import ForeignKeyViolation
from psycopg.types.json import Jsonb

from maintidoc.embeddings import EmbeddingProfile
from maintidoc.vectors import insert_vector, register_profile, search_vectors

pytestmark = pytest.mark.integration

TEXT = EmbeddingProfile("text", "test", "1", 2, {})
IMAGE = EmbeddingProfile("image", "test", "1", 3, {})


def test_exact_search_filters_profiles_and_orders_scores(database):
    conn, _ = database
    document, revision, top, second, image = (uuid4() for _ in range(5))
    with conn.transaction():
        for profile in (TEXT, IMAGE):
            register_profile(conn, profile)
        conn.execute("INSERT INTO documents (id, source_key) VALUES (%s, 'test-source')", (document,))
        conn.execute("""
            INSERT INTO document_revisions (
                id, document_id, content_sha256, pipeline_fingerprint, source_name, source_pdf,
                page_count, synthetic, text_profile_id, image_profile_id)
            VALUES (%s, %s, %s, %s, 'test.pdf', %s, 2, true, %s, %s)
        """, (revision, document, "a" * 64, "b" * 64, b"fixture", TEXT.id, IMAGE.id))
        for content, page, key, kind, description, blob in (
            (top, 1, "first", "text", "One", None),
            (second, 2, "second", "table", "Two", None),
            (image, 1, "figure", "image", None, b"fixture-image"),
        ):
            conn.execute("""
                INSERT INTO content_items (
                    id, revision_id, page, page_count, element_key, kind, text_content, image_content, metadata)
                VALUES (%s, %s, %s, 2, %s, %s, %s, %s, %s)
            """, (content, revision, page, key, kind, description, blob, Jsonb({"bbox": [0, 0, 2, 2]})))
        with pytest.raises(ForeignKeyViolation), conn.transaction():
            conn.execute("""
                INSERT INTO text_embeddings (content_id, revision_id, profile_id, embedding)
                VALUES (%s, %s, %s, '[1,0,0]'::vector)
            """, (top, revision, TEXT.id))
        insert_vector(conn, top, revision, TEXT, [3, 0])
        insert_vector(conn, second, revision, TEXT, [1, 1])
        insert_vector(conn, image, revision, IMAGE, [0, 0, 1])
        conn.execute(
            "UPDATE documents SET active_revision_id = %s, active_sha256 = %s WHERE id = %s",
            (revision, "a" * 64, document),
        )
    hits = search_vectors(conn, TEXT, [1, 0])
    assert [hit["content_id"] for hit in hits] == [top, second]
    assert [hit["score"] for hit in hits] == pytest.approx([1, 2 ** -0.5])
    assert search_vectors(conn, TEXT, [1, 0], page=2, kind="table")[0]["content_id"] == second
    assert search_vectors(conn, TEXT, [1, 0], synthetic=False) == []
    assert search_vectors(conn, TEXT, [1, 0], source_key="unknown") == []
    assert search_vectors(conn, IMAGE, [0, 0, 1])[0]["content_id"] == image
    assert search_vectors(conn, EmbeddingProfile("text", "test", "2", 2, {}), [1, 0]) == []
    with pytest.raises(ValueError, match="dimensions"):
        search_vectors(conn, TEXT, [1, 0, 1])
