"""Ingest and publish document revisions atomically."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from uuid import UUID, uuid5

from psycopg.types.json import Jsonb

from .embeddings import ImageEmbedder, TextEmbedder, fingerprint
from .ocr import OcrProvider
from .pdf import EXTRACTION_VERSION, extract_source, read_pdf
from .vectors import insert_vector, register_profile

DOCUMENT_NAMESPACE = UUID("50739a88-b78c-4416-bbc0-c2b393b59dea")
PUBLICATION_LOCK = 1689493502


class RevisionConflict(ValueError):
    """Another source owns the content, or the active revision changed during preparation."""


@dataclass(frozen=True)
class IngestResult:
    status: str
    source_key: str
    document_id: UUID
    revision_id: UUID
    extraction_ms: float | None = None
    embedding_ms: float | None = None
    publication_ms: float | None = None


def _active_rows(conn, source_key, checksum):
    rows = conn.execute("""
        SELECT d.id, d.source_key, d.active_revision_id, d.active_sha256, r.pipeline_fingerprint
        FROM documents d JOIN document_revisions r ON r.id = d.active_revision_id
        WHERE d.source_key = %s OR d.active_sha256 = %s
    """, (source_key, checksum)).fetchall()
    current = next((row for row in rows if row["source_key"] == source_key), None)
    owner = next((row for row in rows if row["active_sha256"] == checksum), None)
    return current, owner


def _duplicate(source_key, pipeline, current, owner):
    if owner is None:
        return None
    if owner["source_key"] == source_key and current["pipeline_fingerprint"] != pipeline:
        return None
    if owner["source_key"] != source_key and current is not None:
        raise RevisionConflict(f"Content is already active for source {owner['source_key']}")
    return IngestResult("duplicate", owner["source_key"], owner["id"], owner["active_revision_id"])


def ingest_pdf(
    conn, path: Path, source_key: str, text: TextEmbedder, image: ImageEmbedder, *,
    structured: bool = False, ocr: OcrProvider | None = None,
    progress: Callable[[str, int, int], None] | None = None,
) -> IngestResult:
    source_key = source_key.strip()
    if not 1 <= len(source_key) <= 200:
        raise ValueError("Expected a logical source key between 1 and 200 characters")
    if text.profile.modality != "text" or image.profile.modality != "image":
        raise ValueError("The text and visual embedding profiles must match their modality")
    source = read_pdf(path)
    version = EXTRACTION_VERSION
    if structured or ocr is not None:
        version = [version, "structured-v1", structured, (ocr.fingerprint, ocr.dpi) if ocr else None]
    pipeline = fingerprint([version, text.profile.id, image.profile.id])
    # A single snapshot avoids comparing a new checksum owner with a stale source row.
    with conn.transaction():
        current, owner = _active_rows(conn, source_key, source.checksum)
        duplicate = _duplicate(source_key, pipeline, current, owner)
    if duplicate is not None:
        return duplicate

    document_id = uuid5(DOCUMENT_NAMESPACE, source_key)
    revision_id = uuid5(document_id, f"{source.checksum}:{pipeline}")
    start = perf_counter()
    if progress:
        progress("extraction", 0, 0)
    pdf = extract_source(source, structured=structured, ocr=ocr)
    extracted = perf_counter()
    if not pdf.synthetic and any(
        provider.profile.configuration.get("semantic") is False for provider in (text, image)
    ):
        raise ValueError("Fixture embedding providers are restricted to marked synthetic PDFs")
    vectors = []
    for index, item in enumerate(pdf.items):
        if progress:
            progress("embeddings", index, len(pdf.items))
        vectors.append(image.encode_image(item.image) if item.kind == "image" else text.encode_passage(item.text))
    embedded = perf_counter()

    if progress:
        progress("publication", len(pdf.items), len(pdf.items))
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (PUBLICATION_LOCK,))
        latest, owner = _active_rows(conn, source_key, source.checksum)
        duplicate = _duplicate(source_key, pipeline, latest, owner)
        if duplicate is not None:
            return duplicate
        if current != latest:
            raise RevisionConflict("The active revision has changed. Retry from the current state.")
        for provider in (text, image):
            register_profile(conn, provider.profile)
        conn.execute("""
            INSERT INTO documents (id, source_key) VALUES (%s, %s) ON CONFLICT (id) DO NOTHING
        """, (document_id, source_key))
        inserted = conn.execute("""
            INSERT INTO document_revisions (
                id, document_id, content_sha256, pipeline_fingerprint, source_name, source_pdf,
                page_count, synthetic, text_profile_id, image_profile_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO NOTHING
            RETURNING id
        """, (revision_id, document_id, pdf.checksum, pipeline, pdf.name, pdf.data,
              pdf.page_count, pdf.synthetic, text.profile.id, image.profile.id)).fetchone()
        if inserted is not None:
            for item, vector in zip(pdf.items, vectors, strict=True):
                content_id = uuid5(revision_id, f"{item.page}:{item.key}")
                conn.execute("""
                    INSERT INTO content_items (
                        id, revision_id, page, page_count, element_key, kind, text_content, image_content, metadata)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """, (content_id, revision_id, item.page, pdf.page_count, item.key, item.kind,
                      item.text, item.image, Jsonb(item.metadata)))
                profile = image.profile if item.kind == "image" else text.profile
                insert_vector(conn, content_id, revision_id, profile, vector)
        conn.execute("""
            UPDATE documents SET active_revision_id = %s, active_sha256 = %s WHERE id = %s
        """, (revision_id, pdf.checksum, document_id))
    published = perf_counter()
    status = "created" if current is None else "updated" if inserted else "reactivated"
    return IngestResult(
        status, source_key, document_id, revision_id,
        (extracted - start) * 1000, (embedded - extracted) * 1000, (published - embedded) * 1000,
    )


def list_revisions(conn, source_key: str | None = None) -> list[dict]:
    return conn.execute("""
        SELECT d.source_key, d.id AS document_id, r.id AS revision_id,
               r.content_sha256, r.source_name, r.page_count, r.synthetic,
               d.active_revision_id = r.id AS active
        FROM documents d JOIN document_revisions r ON r.document_id = d.id
        WHERE (%s::text IS NULL OR d.source_key = %s)
        ORDER BY d.source_key, r.created_at, r.id
    """, (source_key, source_key)).fetchall()


def delete_document(conn, source_key: str) -> bool:
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (PUBLICATION_LOCK,))
        return conn.execute("DELETE FROM documents WHERE source_key = %s", (source_key,)).rowcount == 1
