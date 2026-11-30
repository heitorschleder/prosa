CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE documents (
    id              bigserial PRIMARY KEY,
    source          text        NOT NULL,
    path            text        NOT NULL,
    title           text        NOT NULL,
    content_sha256  text        NOT NULL,
    embedding_model text        NOT NULL,
    ingested_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (source, path)
);

CREATE TABLE chunks (
    id          bigserial PRIMARY KEY,
    document_id bigint      NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    ordinal     int         NOT NULL,
    heading     text        NOT NULL,
    content     text        NOT NULL,
    embedding   vector(768) NOT NULL,
    tsv         tsvector GENERATED ALWAYS AS (to_tsvector('english', heading || ' ' || content)) STORED,
    UNIQUE (document_id, ordinal)
);

CREATE INDEX chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX chunks_tsv_gin ON chunks USING gin (tsv);
