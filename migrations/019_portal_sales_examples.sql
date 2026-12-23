-- Learned sales examples sent by the Portal (Sales Hub), docs/PRD_GAPS.md "Maqsad in the seller extension". Not in the PRD.
-- source IS NULL = the reviewed imports; 'portal' = sent by the Portal, removed there by source_id (refund, cancel, leader's Remove).
ALTER TABLE sales_memories
    ADD COLUMN source text CHECK (source IN ('portal')),
    ADD COLUMN source_id text,
    ADD COLUMN win_kind text CHECK (win_kind IN ('sale', 'so_far')),
    ADD COLUMN moment_at timestamptz,
    ADD COLUMN reaction text,
    ADD CONSTRAINT sales_memories_portal_complete CHECK (source IS NULL OR (source_id IS NOT NULL AND win_kind IS NOT NULL AND moment_at IS NOT NULL));
CREATE UNIQUE INDEX sales_memories_source ON sales_memories (tenant_id, source, source_id) WHERE source IS NOT NULL;
