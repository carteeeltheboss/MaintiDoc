CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;

CREATE TABLE embedding_profiles (
    id text PRIMARY KEY CHECK (id ~ '^[0-9a-f]{64}$'),
    modality text NOT NULL CHECK (modality IN ('text', 'image')),
    dimensions integer NOT NULL CHECK (dimensions BETWEEN 1 AND 16000),
    model text NOT NULL CHECK (length(model) > 0),
    model_revision text NOT NULL CHECK (length(model_revision) > 0),
    configuration jsonb NOT NULL CHECK (jsonb_typeof(configuration) = 'object'),
    metric text NOT NULL CHECK (metric = 'cosine'),
    UNIQUE (id, modality, dimensions)
);

CREATE TABLE documents (
    id uuid PRIMARY KEY,
    source_key text NOT NULL UNIQUE CHECK (length(trim(source_key)) BETWEEN 1 AND 200),
    active_revision_id uuid,
    active_sha256 text UNIQUE,
    CHECK ((active_revision_id IS NULL) = (active_sha256 IS NULL))
);

CREATE TABLE document_revisions (
    id uuid PRIMARY KEY,
    document_id uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    content_sha256 text NOT NULL CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
    pipeline_fingerprint text NOT NULL CHECK (pipeline_fingerprint ~ '^[0-9a-f]{64}$'),
    source_name text NOT NULL CHECK (length(source_name) > 0),
    source_pdf bytea NOT NULL CHECK (octet_length(source_pdf) > 0),
    page_count integer NOT NULL CHECK (page_count > 0),
    synthetic boolean NOT NULL,
    text_profile_id text NOT NULL REFERENCES embedding_profiles(id),
    image_profile_id text NOT NULL REFERENCES embedding_profiles(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (document_id, id, content_sha256),
    UNIQUE (document_id, content_sha256, pipeline_fingerprint),
    UNIQUE (id, text_profile_id),
    UNIQUE (id, image_profile_id),
    UNIQUE (id, page_count)
);

ALTER TABLE documents ADD CONSTRAINT documents_active_revision_fk
    FOREIGN KEY (id, active_revision_id, active_sha256)
    REFERENCES document_revisions (document_id, id, content_sha256);

CREATE TABLE content_items (
    id uuid PRIMARY KEY,
    revision_id uuid NOT NULL REFERENCES document_revisions(id) ON DELETE CASCADE,
    page integer NOT NULL CHECK (page > 0 AND page <= page_count),
    page_count integer NOT NULL,
    element_key text NOT NULL CHECK (length(element_key) > 0),
    kind text NOT NULL CHECK (kind IN ('text', 'table', 'image')),
    modality text GENERATED ALWAYS AS (CASE WHEN kind = 'image' THEN 'image' ELSE 'text' END) STORED,
    text_content text,
    image_content bytea,
    metadata jsonb NOT NULL CHECK (jsonb_typeof(metadata) = 'object'),
    FOREIGN KEY (revision_id, page_count) REFERENCES document_revisions (id, page_count),
    CHECK (
      (kind = 'image' AND text_content IS NULL AND coalesce(octet_length(image_content), 0) > 0)
      OR (kind IN ('text', 'table') AND coalesce(length(text_content), 0) > 0 AND image_content IS NULL)
    ),
    UNIQUE (revision_id, page, element_key),
    UNIQUE (id, revision_id, modality)
);

CREATE TABLE text_embeddings (
    content_id uuid PRIMARY KEY,
    revision_id uuid NOT NULL,
    profile_id text NOT NULL,
    modality text GENERATED ALWAYS AS ('text'::text) STORED,
    embedding public.vector NOT NULL CHECK (public.vector_norm(embedding) > 0),
    dimensions integer GENERATED ALWAYS AS (public.vector_dims(embedding)) STORED,
    FOREIGN KEY (content_id, revision_id, modality) REFERENCES content_items (id, revision_id, modality) ON DELETE CASCADE,
    FOREIGN KEY (revision_id, profile_id) REFERENCES document_revisions (id, text_profile_id) ON DELETE CASCADE,
    FOREIGN KEY (profile_id, modality, dimensions) REFERENCES embedding_profiles (id, modality, dimensions)
);

CREATE TABLE image_embeddings (
    content_id uuid PRIMARY KEY,
    revision_id uuid NOT NULL,
    profile_id text NOT NULL,
    modality text GENERATED ALWAYS AS ('image'::text) STORED,
    embedding public.vector NOT NULL CHECK (public.vector_norm(embedding) > 0),
    dimensions integer GENERATED ALWAYS AS (public.vector_dims(embedding)) STORED,
    FOREIGN KEY (content_id, revision_id, modality) REFERENCES content_items (id, revision_id, modality) ON DELETE CASCADE,
    FOREIGN KEY (revision_id, profile_id) REFERENCES document_revisions (id, image_profile_id) ON DELETE CASCADE,
    FOREIGN KEY (profile_id, modality, dimensions) REFERENCES embedding_profiles (id, modality, dimensions)
);

CREATE INDEX text_embeddings_revision_idx ON text_embeddings (revision_id, profile_id);
CREATE INDEX image_embeddings_revision_idx ON image_embeddings (revision_id, profile_id);
