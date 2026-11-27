import pytest
from psycopg.errors import RaiseException

from maintidoc.documents import RevisionConflict, delete_document, ingest_pdf, list_revisions
from maintidoc.embeddings import FixtureImageEmbedder, FixtureTextEmbedder
from maintidoc.vectors import search_vectors
from test_pdf import CORPUS

pytestmark = pytest.mark.integration
TEXT, IMAGE = FixtureTextEmbedder(), FixtureImageEmbedder()


def publish(conn, name, source):
    return ingest_pdf(conn, CORPUS / name, source, TEXT, IMAGE)


def test_create_duplicate_update_reactivate_and_delete(database):
    conn, _ = database
    initial = publish(conn, "pompe-axi-r1.pdf", "pompe")
    assert initial.status == "created"
    same = publish(conn, "pompe-axi-r1.pdf", "pompe")
    assert (same.status, same.revision_id) == ("duplicate", initial.revision_id)
    assert same.embedding_ms is None and same.extraction_ms is None
    assert publish(conn, "pompe-axi-r1.pdf", "alias").source_key == "pompe"
    witness = publish(conn, "armoire-luma-r1.pdf", "armoire")
    with pytest.raises(RevisionConflict):
        publish(conn, "armoire-luma-r1.pdf", "pompe")
    second = publish(conn, "pompe-axi-r2.pdf", "pompe")
    assert second.status == "updated" and second.document_id == initial.document_id
    assert second.revision_id != initial.revision_id
    for profile, vector in ((TEXT.profile, [1, 0, 0, 0]), (IMAGE.profile, [1, 0, 0, 0, 0, 0])):
        hits = search_vectors(conn, profile, vector, source_key="pompe")
        assert hits and {hit["revision_id"] for hit in hits} == {second.revision_id}
    conn.commit()
    again = publish(conn, "pompe-axi-r1.pdf", "pompe")
    assert (again.status, again.revision_id) == ("reactivated", initial.revision_id)
    assert delete_document(conn, "pompe") and not delete_document(conn, "pompe")
    assert [row["revision_id"] for row in list_revisions(conn)] == [witness.revision_id]
    for table in ("content_items", "text_embeddings", "image_embeddings"):
        rows = conn.execute(f"SELECT DISTINCT revision_id FROM {table}").fetchall()
        assert [row["revision_id"] for row in rows] == [witness.revision_id]


def test_publication_rolls_back_and_retries_after_image_failure(database):
    conn, _ = database
    initial = publish(conn, "pompe-axi-r1.pdf", "pompe")
    with conn.transaction():
        conn.execute("""
            CREATE FUNCTION fail_image() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'test: image insert rejected'; END;
            $$;
            CREATE TRIGGER fail_image BEFORE INSERT ON image_embeddings
            FOR EACH ROW EXECUTE FUNCTION fail_image();
        """)
    with pytest.raises(RaiseException, match="image insert rejected"):
        publish(conn, "pompe-axi-r2.pdf", "pompe")
    assert [row["revision_id"] for row in list_revisions(conn)] == [initial.revision_id]
    for table in ("content_items", "text_embeddings", "image_embeddings"):
        assert {row["revision_id"] for row in conn.execute(
            f"SELECT DISTINCT revision_id FROM {table}"
        )} == {initial.revision_id}
    conn.execute("DROP TRIGGER fail_image ON image_embeddings")
    conn.commit()
    assert publish(conn, "pompe-axi-r2.pdf", "pompe").status == "updated"
