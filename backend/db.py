"""PostgreSQL pool, schema and queries."""

from __future__ import annotations

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import DATABASE_URL, now_ms

pool: ConnectionPool | None = None


# --------------------------------------------------------------------------- DB
def db() -> ConnectionPool:
    assert pool is not None
    return pool


def one(query: str, params: tuple = ()) -> dict | None:
    with db().connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            row = cur.fetchone()
            return dict(row) if row else None


def all_rows(query: str, params: tuple = ()) -> list[dict]:
    with db().connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            return [dict(r) for r in cur.fetchall()]


def run(query: str, params: tuple = ()) -> None:
    with db().connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)


SCHEMA = """
CREATE TABLE IF NOT EXISTS rooms (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL DEFAULT 'Untitled',
  username TEXT NOT NULL DEFAULT '',
  provider TEXT NOT NULL DEFAULT 'tiktok',
  config JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at BIGINT NOT NULL,
  connected BOOLEAN NOT NULL DEFAULT FALSE,
  connecting BOOLEAN NOT NULL DEFAULT FALSE,
  waiting BOOLEAN NOT NULL DEFAULT FALSE,
  live_ended BOOLEAN NOT NULL DEFAULT FALSE,
  status_message TEXT NOT NULL DEFAULT 'Offline',
  viewers INTEGER NOT NULL DEFAULT 0,
  desired BOOLEAN NOT NULL DEFAULT FALSE,
  session_start BIGINT
);
CREATE INDEX IF NOT EXISTS rooms_username ON rooms(username);
CREATE INDEX IF NOT EXISTS rooms_created ON rooms(created_at);

CREATE TABLE IF NOT EXISTS events (
  id BIGSERIAL PRIMARY KEY,
  room_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  user_name TEXT NOT NULL DEFAULT '',
  user_id TEXT NOT NULL DEFAULT '',
  frame JSONB NOT NULL,
  created_at BIGINT NOT NULL
);
CREATE INDEX IF NOT EXISTS events_room_id ON events(room_id, id);
CREATE INDEX IF NOT EXISTS events_created ON events(created_at);

CREATE TABLE IF NOT EXISTS room_sessions (
  room_id TEXT PRIMARY KEY,
  peak_viewers INTEGER NOT NULL DEFAULT 0,
  total_diamonds INTEGER NOT NULL DEFAULT 0,
  last_viewers INTEGER NOT NULL DEFAULT 0,
  updated_at BIGINT NOT NULL
);

CREATE TABLE IF NOT EXISTS logs (
  id BIGSERIAL PRIMARY KEY,
  level TEXT NOT NULL,
  source TEXT NOT NULL,
  message TEXT NOT NULL,
  created_at BIGINT NOT NULL
);
CREATE INDEX IF NOT EXISTS logs_created ON logs(created_at);

CREATE TABLE IF NOT EXISTS metrics (
  id BIGSERIAL PRIMARY KEY,
  name TEXT NOT NULL,
  value DOUBLE PRECISION NOT NULL,
  created_at BIGINT NOT NULL
);
"""


def init_db() -> None:
    with db().connection() as conn:
        with conn.cursor() as cur:
            cur.execute(SCHEMA)
        conn.commit()


def open_pool() -> ConnectionPool:
    global pool
    pool = ConnectionPool(DATABASE_URL, min_size=1, max_size=10, open=True,
                          kwargs={"row_factory": dict_row})
    return pool


def close_pool() -> None:
    global pool
    if pool is not None:
        pool.close()
        pool = None


def room_dict(r: dict) -> dict:
    return {
        "id": r["id"],
        "name": r["name"],
        "username": r["username"] or "",
        "provider": r["provider"] or "tiktok",
        "config": r["config"] or {},
        "createdAt": r["created_at"],
        "connected": bool(r["connected"]),
        "connecting": bool(r["connecting"]),
        "waiting": bool(r["waiting"]),
        "liveEnded": bool(r["live_ended"]),
        "statusMessage": r["status_message"] or "Offline",
        "viewers": r["viewers"] or 0,
        "desired": bool(r["desired"]),
        "session_start": r.get("session_start"),
    }


def get_room(room_id: str) -> dict | None:
    row = one("SELECT * FROM rooms WHERE id=%s", (room_id,))
    return room_dict(row) if row else None


def get_room_by_username(username: str) -> dict | None:
    row = one("SELECT * FROM rooms WHERE lower(username)=lower(%s) ORDER BY created_at LIMIT 1", (username,))
    return room_dict(row) if row else None


def session_for(room_id: str) -> dict:
    room = get_room(room_id) or {}
    session = one("SELECT * FROM room_sessions WHERE room_id=%s", (room_id,)) or {}
    rows = all_rows(
        "SELECT kind, count(*) AS n FROM events WHERE room_id=%s GROUP BY kind", (room_id,)
    )
    totals = {r["kind"]: int(r["n"]) for r in rows}
    start = room.get("session_start")
    return {
        "connected": bool(room.get("connected")),
        "live_seconds": max(0, (now_ms() - int(start)) // 1000) if start is not None else None,
        "peak_viewers": int(session.get("peak_viewers") or 0),
        "peak_viewers_age": None,
        "repeats": {},
        "topGifters": [],
        "total_diamonds": int(session.get("total_diamonds") or 0),
        "totals": totals,
        "viewers": int(session.get("last_viewers") or room.get("viewers") or 0),
        "viewers_age": None,
    }


def top_chatters(room_id: str, limit: int = 10) -> list[dict]:
    rows = all_rows(
        """SELECT user_name AS name, count(*) AS messages FROM events
           WHERE room_id=%s AND kind='comment' AND user_name<>''
           GROUP BY user_name ORDER BY messages DESC LIMIT %s""",
        (room_id, max(1, min(limit, 50))),
    )
    return [{"name": r["name"], "messages": int(r["messages"])} for r in rows]


def prune_old_events(hours: int = 48) -> int:
    cutoff = now_ms() - hours * 3600_000
    with db().connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM events WHERE created_at < %s", (cutoff,))
            deleted = cur.rowcount
            conn.commit()
    return deleted
