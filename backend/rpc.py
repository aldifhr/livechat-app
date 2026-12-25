"""RPC dispatch used by the Next.js gateway."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException, Request

from .auth import authorized
from .config import log, now_ms
from .db import (
    all_rows,
    get_room,
    get_room_by_username,
    one,
    prune_old_events,
    room_dict,
    run,
    session_for,
    top_chatters,
)
from .frames import page_config, trigger_frame
from .state import (
    broadcast,
    clients,
    persist_and_broadcast,
    set_room_status,
    watchers,
    write_log,
)

def rpc(name: str, args: dict, request: Request) -> Any:
    public = {"rooms:publicList", "events:health"}
    if name not in public and not authorized(request, args):
        raise HTTPException(401, "Invalid or missing token")

    if name == "rooms:list":
        return [room_dict(r) for r in all_rows("SELECT * FROM rooms ORDER BY created_at")]
    if name == "rooms:publicList":
        return [
            {"id": r["id"], "username": r["username"] or "", "name": r["name"],
             "connected": bool(r["connected"]), "provider": r["provider"] or "tiktok"}
            for r in all_rows("SELECT * FROM rooms ORDER BY created_at")
        ]
    if name in ("rooms:get", "rooms:getByExternal"):
        if name == "rooms:get":
            value = args.get("id") or args.get("roomId") or ""
        else:
            value = args.get("externalId") or ""
        return get_room(str(value)) or {"notFound": True}
    if name == "rooms:create":
        room_id = str(uuid.uuid4())
        run(
            "INSERT INTO rooms(id,name,username,provider,config,created_at) VALUES(%s,%s,%s,%s,%s::jsonb,%s)",
            (room_id, str(args.get("name") or "Untitled"), str(args.get("username") or ""),
             str(args.get("provider") or "tiktok"), json.dumps(args.get("config") or {}), now_ms()),
        )
        return get_room(room_id) or {"id": room_id}
    if name == "rooms:update":
        fields = {k: args[k] for k in ("name", "username", "provider") if k in args}
        if fields:
            assignments = ", ".join(f"{k}=%s" for k in fields)
            run(f"UPDATE rooms SET {assignments} WHERE id=%s", (*fields.values(), args.get("roomId")))
        return {"ok": True}
    if name == "rooms:updateConfig":
        run("UPDATE rooms SET config=%s::jsonb WHERE id=%s",
            (json.dumps(args.get("config") or {}), args.get("roomId")))
        room = get_room(str(args.get("roomId")))
        if room:
            asyncio.get_running_loop().create_task(broadcast(room["id"], {
                "type": "config", "config": page_config(room["config"]),
            }))
        return {"ok": True}
    if name == "rooms:deleteRoom":
        room_id = str(args.get("roomId"))
        watcher = watchers.pop(room_id, None)
        if watcher:
            asyncio.get_running_loop().create_task(watcher.stop())
        for table in ("events", "room_sessions"):
            run(f"DELETE FROM {table} WHERE room_id=%s", (room_id,))
        run("DELETE FROM rooms WHERE id=%s", (room_id,))
        return {"ok": True}
    if name == "rooms:findOrCreateByUsername":
        username = str(args.get("username") or "").lstrip("@")
        room = get_room_by_username(username)
        if not room:
            room_id = str(uuid.uuid4())
            run(
                "INSERT INTO rooms(id,name,username,provider,config,created_at) VALUES(%s,%s,%s,%s,%s::jsonb,%s)",
                (room_id, username, username, str(args.get("provider") or "tiktok"),
                 json.dumps(args.get("config") or {}), now_ms()),
            )
            room = get_room(room_id)
        return {"id": room["id"], "created": True}
    if name == "rooms:setStatus":
        set_room_status(str(args.get("roomId")), **{k: v for k, v in args.items() if k != "roomId" and k != "token"})
        return {"ok": True}
    if name == "rooms:setDesired":
        run("UPDATE rooms SET desired=%s WHERE id=%s", (bool(args.get("desired")), args.get("roomId")))
        return {"ok": True}
    if name == "rooms:getSession":
        return session_for(str(args.get("roomId")))
    if name == "rooms:analytics":
        provider = str(args.get("provider") or "")
        rooms = [room_dict(r) for r in all_rows("SELECT * FROM rooms ORDER BY created_at")]
        entries = []
        total_viewers = total_peak = total_diamonds = total_events = 0
        for r in rooms:
            if provider and r["provider"] != provider:
                continue
            s = session_for(r["id"])
            viewers = int(s.get("viewers") or 0)
            peak = int(s.get("peak_viewers") or 0)
            diamonds = int(s.get("total_diamonds") or 0)
            events = sum(int(n) for n in (s.get("totals") or {}).values())
            total_viewers += viewers
            total_peak += peak
            total_diamonds += diamonds
            total_events += events
            entries.append({
                "id": r["id"], "username": r["username"], "connected": r["connected"],
                "viewers": viewers, "peak_viewers": peak, "total_diamonds": diamonds,
                "events": events, "live_seconds": s.get("live_seconds"),
            })
        return {"total_rooms": len(entries), "total_viewers": total_viewers,
                "total_peak_viewers": total_peak, "total_diamonds": total_diamonds,
                "total_events": total_events, "rooms": entries, "topGifters": []}
    if name == "events:health":
        with_rooms = bool(args.get("withRooms"))
        payload: dict[str, Any] = {"status": "ok", "activeRooms": len(watchers),
                                   "websocketConnections": sum(len(v) for v in clients.values())}
        if with_rooms:
            payload["rooms"] = [room_dict(r) for r in all_rows("SELECT * FROM rooms ORDER BY created_at")]
        return payload
    if name == "events:metricsSummary":
        return {"rooms": len(all_rows("SELECT id FROM rooms")), "events": len(all_rows("SELECT id FROM events")),
                "logs": len(all_rows("SELECT id FROM logs"))}
    if name == "events:listLogs":
        limit = max(1, min(int(args.get("limit") or 200), 500))
        rows = all_rows("SELECT * FROM logs ORDER BY created_at DESC LIMIT 500")
        rank = {"debug": 0, "info": 1, "warning": 2, "error": 3, "critical": 4}
        min_rank = rank.get(str(args.get("level") or "info"), 1)
        needle = str(args.get("q") or "").lower()
        matched = [
            r for r in rows
            if rank.get(r["level"], 1) >= min_rank
            and (not needle or needle in (r["message"] + r["source"]).lower())
        ]
        return {"capacity": 500, "total": len(matched), "entries": [
            {"level": r["level"], "source": r["source"], "message": r["message"],
             "createdAt": r["created_at"],
             "at": datetime.fromtimestamp(int(r["created_at"]) / 1000, tz=timezone.utc).isoformat()}
            for r in matched[:limit]
        ]}
    if name == "events:appendLog":
        write_log(str(args.get("level") or "info"), str(args.get("source") or "backend"),
                  str(args.get("message") or ""))
        return {"ok": True}
    if name == "events:appendEvent":
        async_task = asyncio.get_running_loop().create_task(
            persist_and_broadcast(str(args.get("roomId")), str(args.get("kind") or "alert"),
                                  args.get("frame") or trigger_frame(args))
        )
        async_task.add_done_callback(lambda t: t.exception() and log.error("appendEvent failed: %s", t.exception()))
        return {"ok": True}
    if name == "events:trigger":
        frame = trigger_frame(args)
        user = {"user": str(args.get("user") or ""), "userId": str(args.get("userId") or "")}
        async_task = asyncio.get_running_loop().create_task(
            persist_and_broadcast(str(args.get("roomId")), str(args.get("kind") or "alert"), frame, user)
        )
        async_task.add_done_callback(lambda t: t.exception() and log.error("trigger failed: %s", t.exception()))
        return {"ok": True}
    if name == "events:latestCursor":
        row = one("SELECT id FROM events WHERE room_id=%s ORDER BY id DESC LIMIT 1", (args.get("roomId"),))
        return int(row["id"]) if row else 0
    if name == "events:recentForRoom":
        cursor = int(args.get("sinceCreationTime") or 0)
        limit = max(1, min(int(args.get("limit") or 100), 500))
        rows = all_rows("SELECT id, frame FROM events WHERE room_id=%s AND id>%s ORDER BY id LIMIT %s",
                        (args.get("roomId"), cursor, limit))
        return [{"frame": r["frame"], "cursor": r["id"]} for r in rows]
    if name == "events:topChatters":
        return top_chatters(str(args.get("roomId")), int(args.get("limit") or 10))
    if name == "cleanup:pruneOldEvents":
        return {"deleted": prune_old_events(int(args.get("olderThanHours") or 48))}
    raise HTTPException(404, f"unknown rpc {name}")
