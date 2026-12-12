-- StreamKit backend schema (PostgreSQL).
--
-- Reconstructed from the statements in `src/main.rs`: every table and column
-- below is one the service reads or writes. It is written with IF NOT EXISTS so
-- it can be applied to an existing deployment without touching what is there;
-- a column that differs on an older database should be reconciled by hand.
--
-- Apply with:
--   psql "$STREAMKIT_DB_URL" -f schema.sql

CREATE TABLE IF NOT EXISTS rooms (
    id             TEXT PRIMARY KEY,
    name           TEXT        NOT NULL DEFAULT 'Untitled',
    username       TEXT        NOT NULL DEFAULT '',
    provider       TEXT        NOT NULL DEFAULT 'tiktok',
    config         JSONB       NOT NULL DEFAULT '{}'::jsonb,
    created_at     BIGINT      NOT NULL,
    connected      BOOLEAN     NOT NULL DEFAULT FALSE,
    connecting     BOOLEAN     NOT NULL DEFAULT FALSE,
    waiting        BOOLEAN     NOT NULL DEFAULT FALSE,
    live_ended     BOOLEAN     NOT NULL DEFAULT FALSE,
    status_message TEXT        NOT NULL DEFAULT '',
    viewers        INTEGER     NOT NULL DEFAULT 0,
    desired        BOOLEAN     NOT NULL DEFAULT FALSE,
    session_start  BIGINT
);

-- Handles are looked up case-insensitively (`lower(username)`).
CREATE INDEX IF NOT EXISTS rooms_username_lower_idx ON rooms (lower(username));

CREATE TABLE IF NOT EXISTS events (
    id         BIGSERIAL PRIMARY KEY,
    room_id    TEXT   NOT NULL,
    kind       TEXT   NOT NULL,
    user_name  TEXT   NOT NULL DEFAULT '',
    user_id    TEXT   NOT NULL DEFAULT '',
    frame      JSONB  NOT NULL,
    created_at BIGINT NOT NULL
);

-- The two access shapes: one room's events in cursor order, and pruning by age.
CREATE INDEX IF NOT EXISTS events_room_id_idx ON events (room_id, id);
CREATE INDEX IF NOT EXISTS events_created_at_idx ON events (created_at);

CREATE TABLE IF NOT EXISTS room_sessions (
    room_id        TEXT PRIMARY KEY,
    peak_viewers   INTEGER NOT NULL DEFAULT 0,
    total_diamonds INTEGER NOT NULL DEFAULT 0,
    last_viewers   INTEGER NOT NULL DEFAULT 0,
    updated_at     BIGINT  NOT NULL
);

CREATE TABLE IF NOT EXISTS logs (
    id         BIGSERIAL PRIMARY KEY,
    level      TEXT   NOT NULL,
    source     TEXT   NOT NULL,
    message    TEXT   NOT NULL,
    created_at BIGINT NOT NULL
);

CREATE INDEX IF NOT EXISTS logs_created_at_idx ON logs (created_at DESC);
