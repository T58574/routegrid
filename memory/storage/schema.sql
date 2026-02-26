-- NEXUS Memory System — Supabase PostgreSQL Schema
-- Run this in Supabase SQL Editor to initialize the database.

-- ============================================================
-- Long-term memories (facts, preferences, learned context)
-- ============================================================
CREATE TABLE IF NOT EXISTS memories (
    id BIGSERIAL PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'default',
    content TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'general',
    importance INT NOT NULL DEFAULT 5 CHECK (importance BETWEEN 1 AND 10),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Full-text search: GIN index with Russian config (also handles English)
CREATE INDEX IF NOT EXISTS memories_fts_ru
    ON memories USING GIN (to_tsvector('russian', content));

CREATE INDEX IF NOT EXISTS memories_user_id_idx
    ON memories (user_id);

CREATE INDEX IF NOT EXISTS memories_category_idx
    ON memories (user_id, category);

-- ============================================================
-- Conversation messages (chat history)
-- ============================================================
CREATE TABLE IF NOT EXISTS conversations (
    id BIGSERIAL PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'default',
    session_id TEXT NOT NULL DEFAULT 'default',
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS conversations_session_idx
    ON conversations (user_id, session_id, created_at DESC);

-- ============================================================
-- Context summaries (compressed old conversations)
-- ============================================================
CREATE TABLE IF NOT EXISTS summaries (
    id BIGSERIAL PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'default',
    session_id TEXT NOT NULL DEFAULT 'default',
    summary TEXT NOT NULL,
    message_range TEXT,          -- e.g. "msg 1-20" for reference
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS summaries_session_idx
    ON summaries (user_id, session_id, created_at DESC);

-- ============================================================
-- User preferences (JSONB key-value store)
-- ============================================================
CREATE TABLE IF NOT EXISTS user_preferences (
    user_id TEXT PRIMARY KEY DEFAULT 'default',
    preferences JSONB NOT NULL DEFAULT '{}',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================
-- Auto-update updated_at on memories
-- ============================================================
CREATE OR REPLACE FUNCTION update_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER memories_updated_at
    BEFORE UPDATE ON memories
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at();

CREATE TRIGGER user_preferences_updated_at
    BEFORE UPDATE ON user_preferences
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at();

-- ============================================================
-- Row Level Security (allow all for service_role key)
-- ============================================================
ALTER TABLE memories ENABLE ROW LEVEL SECURITY;
ALTER TABLE conversations ENABLE ROW LEVEL SECURITY;
ALTER TABLE summaries ENABLE ROW LEVEL SECURITY;
ALTER TABLE user_preferences ENABLE ROW LEVEL SECURITY;

-- Service role bypass (used by the bot's server-side key)
CREATE POLICY "Service role full access" ON memories
    FOR ALL USING (true) WITH CHECK (true);

CREATE POLICY "Service role full access" ON conversations
    FOR ALL USING (true) WITH CHECK (true);

CREATE POLICY "Service role full access" ON summaries
    FOR ALL USING (true) WITH CHECK (true);

CREATE POLICY "Service role full access" ON user_preferences
    FOR ALL USING (true) WITH CHECK (true);
