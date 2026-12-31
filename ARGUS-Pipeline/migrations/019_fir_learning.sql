CREATE TABLE IF NOT EXISTS fir_field_reviews (
    review_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id UUID NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
    source_file_id TEXT NOT NULL,
    source_sha256 TEXT NOT NULL,
    jurisdiction TEXT NOT NULL,
    reviewed_by TEXT NOT NULL,
    reviewed_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    fields JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS fir_field_reviews_jurisdiction_idx ON fir_field_reviews(jurisdiction, reviewed_at);
CREATE INDEX IF NOT EXISTS fir_field_reviews_source_idx ON fir_field_reviews(case_id, source_sha256, reviewed_at DESC);
