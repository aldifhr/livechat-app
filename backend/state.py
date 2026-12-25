"""Live sockets, watchers and event persistence."""

from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from typing import TYPE_CHECKING, Any

from fastapi import WebSocket

from .config import now_ms
from .db import db, get_room, run
from .frames import status_frame

if TYPE_CHECKING:
    from .watcher import Watcher

# ------------------------------------------------------------------ websockets
clients: dict[str, set[WebSocket]] = defaultdict(set)
watchers: dict[str, "Watcher"] = {}


async def broadcast(room_id: str, frame: dict) -> None:
    payload = json.dumps(frame, ensure_ascii=False, default=str)
    dead = []
    for ws in list(clients.get(room_id, ())):
        try:
            await ws.send_text(payload)
        except Exception:
            dead.append(ws)
    for ws in dead:
        clients[room_id].discard(ws)


async def persist_and_broadcast(room_id: str, kind: str, frame: dict, user: dict | None = None) -> int:
    user = user or {}
    created = now_ms()
    with db().connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO events(room_id,kind,user_name,user_id,frame,created_at) VALUES(%s,%s,%s,%s,%s::jsonb,%s) RETURNING id AS event_id",
                (room_id, kind, user.get("user", ""), user.get("userId", ""), json.dumps(frame, ensure_ascii=False, default=str), created),
            )
            event_id = int(cur.fetchone()["event_id"])
            cur.execute(
                """INSERT INTO room_sessions(room_id,peak_viewers,total_diamonds,last_viewers,updated_at)
                   VALUES(%s,0,0,0,%s) ON CONFLICT (room_id) DO NOTHING""",
                (room_id, created),
            )
            if kind == "viewers" and isinstance(frame.get("count"), (int, float)):
                cur.execute(
                    """UPDATE room_sessions SET last_viewers=%s,
                       peak_viewers=GREATEST(peak_viewers,%s), updated_at=%s WHERE room_id=%s""",
                    (int(frame["count"]), int(frame["count"]), created, room_id),
                )
            if kind == "gift" and isinstance(frame.get("diamonds"), (int, float)):
                cur.execute(
                    "UPDATE room_sessions SET total_diamonds=total_diamonds+%s, updated_at=%s WHERE room_id=%s",
                    (int(frame["diamonds"]), created, room_id),
                )
            conn.commit()
    await broadcast(room_id, frame)
    return event_id


def set_room_status(room_id: str, **fields: Any) -> None:
    columns = {
        "connected": "connected",
        "connecting": "connecting",
        "waiting": "waiting",
        "live_ended": "live_ended",
        "viewers": "viewers",
        "desired": "desired",
        "session_start": "session_start",
    }
    values: dict[str, Any] = {}
    for key, value in fields.items():
        if key == "message":
            values["status_message"] = value
        elif key in columns:
            values[columns[key]] = value
    if not values:
        return
    assignments = ", ".join(f"{k}=%s" for k in values)
    with db().connection() as conn:
        with conn.cursor() as cur:
            cur.execute(f"UPDATE rooms SET {assignments} WHERE id=%s", (*values.values(), room_id))
            conn.commit()
    room = get_room(room_id)
    if room:
        asyncio.get_running_loop().create_task(broadcast(room_id, status_frame(room)))


def write_log(level: str, source: str, message: str) -> None:
    run("INSERT INTO logs(level,source,message,created_at) VALUES(%s,%s,%s,%s)", (level, source, str(message)[:500], now_ms()))
