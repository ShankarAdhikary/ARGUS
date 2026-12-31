-- An officer may submit a corrected review later. Preserve both revisions;
-- training selects the latest review per case and source checksum.
ALTER TABLE fir_field_reviews
    DROP CONSTRAINT IF EXISTS fir_field_reviews_case_id_source_sha256_key;
