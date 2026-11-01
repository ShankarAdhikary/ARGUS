-- Pattern review context: preserve who reviewed a lead, when, and why.
ALTER TABLE pattern_feedback ADD COLUMN IF NOT EXISTS review_note TEXT;
ALTER TABLE pattern_feedback ADD COLUMN IF NOT EXISTS reviewed_by TEXT;
ALTER TABLE pattern_feedback ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ;
