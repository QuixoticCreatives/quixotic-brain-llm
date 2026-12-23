-- Owner 2026-12-23: a sales manager reviews every sales example before it is used, and top sellers' examples come first.
-- docs/PRD_GAPS.md "Top sellers first, reviewed examples only". Fits PRD §3/§9/§15 (nothing auto-approved).
-- seller_score = the seller's share of ended chats that were paid, divided by the best seller's share (1 = best). No seller is named.
ALTER TABLE sales_memories
    ADD COLUMN seller_score double precision CHECK (seller_score >= 0 AND seller_score <= 1),
    ADD COLUMN review_status text NOT NULL DEFAULT 'pending' CHECK (review_status IN ('pending', 'approved', 'rejected')),
    ADD COLUMN reviewed_by uuid REFERENCES users (id) ON DELETE SET NULL,
    ADD COLUMN reviewed_at timestamptz;
-- Imports already in use before this date keep working (reviewed_by stays empty, so they can be told apart); Portal examples wait.
UPDATE sales_memories SET review_status = 'approved' WHERE source IS NULL;
CREATE INDEX sales_memories_review ON sales_memories (tenant_id, review_status, department_id);
