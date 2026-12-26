"""Exact, profile-scoped pgvector queries with separate tables per modality."""

from collections.abc import Sequence
from uuid import UUID

from psycopg import sql
from psycopg.types.json import Jsonb

from .embeddings import EmbeddingProfile, normalized_vector

TABLES = {"text": sql.Identifier("text_embeddings"), "image": sql.Identifier("image_embeddings")}


def _vector_literal(vector: Sequence[float], profile: EmbeddingProfile) -> str:
    return "[" + ",".join(map(str, normalized_vector(vector, profile.dimensions))) + "]"


def register_profile(conn, profile: EmbeddingProfile) -> None:
    conn.execute("""
        INSERT INTO embedding_profiles (id, modality, dimensions, model, model_revision, configuration, metric)
        VALUES (%s, %s, %s, %s, %s, %s, 'cosine')
        ON CONFLICT (id) DO NOTHING
    """, (profile.id, profile.modality, profile.dimensions, profile.model, profile.revision,
          Jsonb({**profile.configuration, "storage_normalization": "l2-v1"})))


def insert_vector(
    conn, content_id: UUID, revision_id: UUID, profile: EmbeddingProfile, vector: Sequence[float]
) -> None:
    conn.execute(sql.SQL("""
        INSERT INTO {} (content_id, revision_id, profile_id, embedding)
        VALUES (%s, %s, %s, %s::public.vector)
    """).format(TABLES[profile.modality]),
        (content_id, revision_id, profile.id, _vector_literal(vector, profile)))


def search_vectors(
    conn,
    profile: EmbeddingProfile,
    vector: Sequence[float],
    *,
    limit: int = 5,
    source_key: str | None = None,
    source_keys: Sequence[str] | None = None,
    page: int | None = None,
    kind: str | None = None,
    synthetic: bool | None = None,
    profiles: tuple[str, str] | None = None,
) -> list[dict]:
    if not 1 <= limit <= 100 or (page is not None and page < 1):
        raise ValueError("Expected limit from 1 to 100 and a positive page")
    if kind is not None and kind not in ("text", "table", "image"):
        raise ValueError("Unknown content kind")
    literal = _vector_literal(vector, profile)
    query = sql.SQL("""
        WITH candidates AS MATERIALIZED (
            SELECT d.id AS document_id, d.source_key, r.id AS revision_id, r.content_sha256,
                   r.source_name, r.synthetic, c.id AS content_id, c.page, c.kind,
                   c.element_key, c.text_content, c.metadata, e.embedding
            FROM {} e
            JOIN content_items c ON c.id = e.content_id
            JOIN document_revisions r ON r.id = e.revision_id
            JOIN documents d ON d.active_revision_id = r.id
            WHERE e.profile_id = %(profile)s
              AND (%(source)s::text IS NULL OR d.source_key = %(source)s)
              AND (%(sources)s::text[] IS NULL OR d.source_key = ANY(%(sources)s::text[]))
              AND (%(page)s::integer IS NULL OR c.page = %(page)s)
              AND (%(kind)s::text IS NULL OR c.kind = %(kind)s)
              AND (%(synthetic)s::boolean IS NULL OR r.synthetic = %(synthetic)s)
              AND (%(text_profile)s::text IS NULL OR r.text_profile_id = %(text_profile)s)
              AND (%(image_profile)s::text IS NULL OR r.image_profile_id = %(image_profile)s)
        )
        SELECT document_id, source_key, revision_id, content_sha256, source_name, synthetic,
               content_id, page, kind, element_key, text_content, metadata,
               1 - (embedding OPERATOR(public.<=>) %(vector)s::public.vector) AS score
        FROM candidates
        ORDER BY score DESC, content_id
        LIMIT %(limit)s
    """).format(TABLES[profile.modality])
    return conn.execute(query, {
        "profile": profile.id, "source": source_key,
        "sources": list(source_keys) if source_keys is not None else None, "page": page, "kind": kind,
        "synthetic": synthetic, "vector": literal, "limit": limit,
        "text_profile": profiles[0] if profiles else None,
        "image_profile": profiles[1] if profiles else None,
    }).fetchall()
