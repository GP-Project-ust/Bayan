-- Safe/idempotent schema addition. Existing records stay NULL because their
-- original scene is unknowable; API reads intentionally hide those records.
ALTER TABLE bay_conversations
    ADD COLUMN IF NOT EXISTS scene_id TEXT;

CREATE INDEX IF NOT EXISTS ix_bay_conv_tenant_user_scene
    ON bay_conversations (tenant_id, user_id, scene_id, updated_at DESC);
