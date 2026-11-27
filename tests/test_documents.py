import json
import os
import subprocess
import sys
from pathlib import Path

import pymupdf
import pytest
from psycopg import OperationalError, sql
from psycopg.errors import RaiseException

from maintidoc.db import connect
from maintidoc.documents import RevisionConflict, delete_document, ingest_pdf, list_revisions
from maintidoc.embeddings import EmbeddingProfile, FixtureImageEmbedder, FixtureTextEmbedder
from maintidoc.pdf import SYNTHETIC_MARKER
from maintidoc.vectors import search_vectors

pytestmark = pytest.mark.integration
CORPUS = Path(__file__).resolve().parents[1] / "corpus" / "synthetic"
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


def _select_schema(conn, schema):
    conn.execute(sql.SQL("SET search_path TO {}, public").format(schema))
    conn.commit()


def _active_ids(conn):
    text = search_vectors(conn, TEXT.profile, [1, 0, 0, 0])
    images = search_vectors(conn, IMAGE.profile, [1, 0, 0, 0, 0, 0])
    return [{row["revision_id"] for row in branch} for branch in (text, images)]


def test_concurrent_reader_sees_one_revision_for_both_branches(database):
    writer, schema = database
    first = publish(writer, "pompe-axi-r1.pdf", "pompe")
    with connect() as reader:
        _select_schema(reader, schema)
        with reader.transaction():
            reader.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            assert _active_ids(reader) == [{first.revision_id}, {first.revision_id}]
            second = publish(writer, "pompe-axi-r2.pdf", "pompe")
            assert _active_ids(reader) == [{first.revision_id}, {first.revision_id}]
        assert _active_ids(reader) == [{second.revision_id}, {second.revision_id}]


def test_same_pdf_with_new_model_profile_publishes_a_distinct_revision(database):
    class NewTextFixture(FixtureTextEmbedder):
        profile = EmbeddingProfile("text", "maintidoc-test-fixture", "2", 7, {"semantic": False})

    conn, _ = database
    initial = publish(conn, "pompe-axi-r1.pdf", "pompe")
    upgraded = ingest_pdf(conn, CORPUS / "pompe-axi-r1.pdf", "pompe", NewTextFixture(), IMAGE)
    assert upgraded.status == "updated" and upgraded.document_id == initial.document_id
    assert upgraded.revision_id != initial.revision_id
    assert search_vectors(conn, TEXT.profile, [1, 0, 0, 0]) == []
    hits = search_vectors(conn, NewTextFixture.profile, [1, 0, 0, 0, 0, 0, 0])
    assert hits and {hit["revision_id"] for hit in hits} == {upgraded.revision_id}
    assert {hit["revision_id"] for hit in search_vectors(
        conn, IMAGE.profile, [1, 0, 0, 0, 0, 0],
    )} == {upgraded.revision_id}


def test_interrupted_database_session_rolls_back_and_can_retry(database):
    observer, schema = database
    first = publish(observer, "pompe-axi-r1.pdf", "pompe")
    observer.execute("""
        CREATE FUNCTION disconnect_writer() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            PERFORM pg_terminate_backend(pg_backend_pid());
            PERFORM pg_sleep(0.05);
            RAISE EXCEPTION 'test: connection termination did not take effect';
        END;
        $$;
        CREATE TRIGGER disconnect_writer BEFORE INSERT ON image_embeddings
        FOR EACH ROW EXECUTE FUNCTION disconnect_writer();
    """)
    observer.commit()
    with pytest.raises(OperationalError), connect() as writer:
        _select_schema(writer, schema)
        publish(writer, "pompe-axi-r2.pdf", "pompe")
    assert _active_ids(observer) == [{first.revision_id}, {first.revision_id}]
    assert len(list_revisions(observer)) == 1
    observer.execute("DROP TRIGGER disconnect_writer ON image_embeddings")
    observer.commit()
    assert publish(observer, "pompe-axi-r2.pdf", "pompe").status == "updated"


def test_text_only_pdf_and_fixture_guard(database, tmp_path):
    conn, _ = database
    source = tmp_path / "text-only.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((50, 50), "Fixture - only text")
        pdf.save(source)
        with pytest.raises(ValueError, match="restricted"):
            ingest_pdf(conn, source, "text-only", TEXT, IMAGE)
        pdf.set_metadata({"keywords": SYNTHETIC_MARKER})
        pdf.save(source)
    revision = ingest_pdf(conn, source, "text-only", TEXT, IMAGE).revision_id
    assert _active_ids(conn) == [{revision}, set()]


def test_cli_exercises_both_branches_and_preserves_json_output(database):
    conn, _ = database
    schema = conn.execute("SELECT current_schema() AS name").fetchone()["name"]
    conn.commit()
    env = dict(os.environ, PGOPTIONS=f"-c search_path={schema},public")

    def run(*args):
        result = subprocess.run(
            [sys.executable, "-m", "maintidoc", *args], env=env, check=True,
            capture_output=True, text=True, timeout=20,
        )
        return json.loads(result.stdout)

    source = ("--source", "demo")
    first = run("ingest", str(CORPUS / "pompe-axi-r1.pdf"), *source, "--fixture-vectors")
    assert first["status"] == "created" and first["embedding_type"] == "synthetic_fixture"
    replay = run("ingest", str(CORPUS / "pompe-axi-r1.pdf"), *source, "--fixture-vectors")
    assert replay["status"] == "duplicate"
    table = run("search", "text", *source, "--kind", "table", "--vector", "1", "0", "0", "0")["hits"][0]
    figure = run("search", "image", *source, "--vector", "1", "0", "0", "0", "0", "0")["hits"][0]
    assert table["revision_id"] == figure["revision_id"] == first["revision_id"]
    assert table["synthetic"] and figure["synthetic"] and "PX-11" in table["text_content"]
    second = run("ingest", str(CORPUS / "pompe-axi-r2.pdf"), *source, "--fixture-vectors")
    assert second["status"] == "updated" and first["document_id"] == second["document_id"]
    assert sorted(row["active"] for row in run("revisions", *source)) == [False, True]
    assert run("delete", *source)["deleted"]
    assert run("search", "text", *source, "--vector", "1", "0", "0", "0")["hits"] == []


@pytest.mark.restart
@pytest.mark.skipif(os.getenv("MAINTIDOC_TEST_RESTART") != "1", reason="explicit Compose restart opt-in")
def test_persistence_after_docker_compose_restart(database):
    conn, schema = database
    first = publish(conn, "pompe-axi-r1.pdf", "pompe")
    before = conn.execute("SELECT pg_postmaster_start_time() AS started").fetchone()["started"]
    conn.close()
    root = CORPUS.parents[1]
    subprocess.run(["docker", "compose", "restart", "db"], check=True, cwd=root, timeout=60)
    subprocess.run(
        ["docker", "compose", "up", "-d", "--pull", "never", "--wait", "--wait-timeout", "30"],
        check=True, cwd=root, timeout=60,
    )
    with connect() as restarted:
        _select_schema(restarted, schema)
        after = restarted.execute("SELECT pg_postmaster_start_time() AS started").fetchone()["started"]
        assert after > before
        assert _active_ids(restarted) == [{first.revision_id}, {first.revision_id}]
        assert publish(restarted, "pompe-axi-r1.pdf", "pompe").status == "duplicate"
