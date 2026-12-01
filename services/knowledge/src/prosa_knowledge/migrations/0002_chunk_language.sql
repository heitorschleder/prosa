-- Portuguese documents (the study guides) get the Portuguese text-search config: its stemmer joins
-- "operação"/"operações" and its stop list drops "o", "de", "que". Each chunk records its language
-- and the generated tsvector picks the config from it (to_tsvector with a literal config is immutable).
ALTER TABLE chunks
    ADD COLUMN language text NOT NULL DEFAULT 'english' CHECK (language IN ('english', 'portuguese'));

DROP INDEX chunks_tsv_gin;
ALTER TABLE chunks DROP COLUMN tsv;
ALTER TABLE chunks ADD COLUMN tsv tsvector GENERATED ALWAYS AS (
    CASE WHEN language = 'portuguese'
        THEN to_tsvector('portuguese', heading || ' ' || content)
        ELSE to_tsvector('english', heading || ' ' || content)
    END
) STORED;
CREATE INDEX chunks_tsv_gin ON chunks USING gin (tsv);

-- The chunker changed with this release (later level-1 headings now head the path), so stored
-- documents are marked stale and the next ingest re-chunks them.
UPDATE documents SET content_sha256 = '';
