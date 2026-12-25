"""FastAPI entrypoint: lifespan, control endpoints and WebSocket fan-out."""

from __future__ import annotations

import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from .auth import authorized
from .config import AUTO_ROOM_QUOTA, PORT, log, now_ms
from .db import (
    all_rows,
    close_pool,
    get_room,
    get_room_by_username,
    init_db,
    one,
    open_pool,
    prune_old_events,
    run,
    top_chatters,
)
from .frames import page_config, status_frame
from .rpc import rpc
from .state import clients, set_room_status, watchers
from .watcher import Watcher


@asynccontextmanager
async def lifespan(_app: FastAPI):
    open_pool()
    init_db()
    prune_old_events()
    for room in all_rows("SELECT * FROM rooms WHERE desired=TRUE AND username<>''"):
        log.info("restoring @%s after restart", room["username"])
        watchers[room["id"]] = Watcher(room["id"], room["username"])
        asyncio.create_task(watchers[room["id"]].start())
    yield
    for watcher in list(watchers.values()):
        await watcher.stop()
    close_pool()

app = FastAPI(title="StreamKit backend", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.post("/rpc")
async def rpc_endpoint(request: Request) -> Any:
    body = await request.json()
    name = str(body.get("path") or "")
    args = body.get("args") or {}
    return rpc(name, args, request)


# ------------------------------------------------------------- control endpoints
@app.get("/health")
def health() -> dict:
    return {"status": "ok", "activeRooms": len(watchers),
            "websocketConnections": sum(len(v) for v in clients.values())}


async def connect_room(room_id: str, username: str) -> dict:
    username = username.strip().lstrip("@")
    existing = watchers.get(room_id)
    if existing and existing.running and existing.username == username:
        return {"room_id": room_id, "status": "already-connected", "username": username, "connected": True}
    if existing:
        await existing.stop()
        watchers.pop(room_id, None)
    run("UPDATE rooms SET username=%s, desired=TRUE WHERE id=%s", (username, room_id))
    watcher = Watcher(room_id, username)
    watchers[room_id] = watcher
    asyncio.create_task(watcher.start())
    return {"room_id": room_id, "status": "connecting", "username": username, "provider": "tiktok"}


async def disconnect_room(room_id: str) -> dict:
    run("UPDATE rooms SET desired=FALSE WHERE id=%s", (room_id,))
    watcher = watchers.pop(room_id, None)
    if watcher:
        await watcher.stop()
    set_room_status(room_id, connected=False, connecting=False, waiting=False,
                    viewers=0, message="Disconnected")
    return {"status": "disconnected"}


@app.post("/api/room-connect-by-username")
async def connect_by_username(request: Request) -> dict:
    body = await request.json()
    username = str(body.get("username") or "").strip().lstrip("@")
    if not username:
        raise HTTPException(400, "username is required")
    room = get_room_by_username(username)
    if not room:
        count = int((one("SELECT count(*)::int AS n FROM rooms") or {}).get("n") or 0)
        if count >= AUTO_ROOM_QUOTA:
            raise HTTPException(429, "room quota reached")
        room_id = str(uuid.uuid4())
        run("INSERT INTO rooms(id,name,username,provider,config,created_at) VALUES(%s,%s,%s,%s,%s::jsonb,%s)",
            (room_id, username, username, "tiktok", "{}", now_ms()))
    else:
        room_id = room["id"]
    return await connect_room(room_id, username)


@app.post("/api/room-connect/{room_id}")
async def connect_existing(room_id: str, request: Request) -> dict:
    if not authorized(request):
        raise HTTPException(401, "Invalid or missing token")
    room = get_room(room_id)
    if not room or not room["username"]:
        raise HTTPException(409, "room has no username configured")
    return await connect_room(room_id, room["username"])


@app.post("/api/connect")
async def connect_direct(request: Request) -> dict:
    if not authorized(request):
        raise HTTPException(401, "Invalid or missing token")
    body = await request.json()
    username = str(body.get("username") or "").strip().lstrip("@")
    if not username:
        raise HTTPException(400, "username is required")
    room_id = str(body.get("room_id") or "default")
    if not get_room(room_id):
        run("INSERT INTO rooms(id,name,username,provider,config,created_at) VALUES(%s,%s,%s,%s,%s::jsonb,%s)",
            (room_id, username, username, "tiktok", "{}", now_ms()))
    return await connect_room(room_id, username)


@app.post("/api/disconnect")
async def disconnect(request: Request) -> dict:
    if not authorized(request):
        raise HTTPException(401, "Invalid or missing token")
    body = await request.json()
    return await disconnect_room(str(body.get("room_id") or "default"))


# ------------------------------------------------------------------- websockets
@app.websocket("/ws/{client_type}/{room_id}")
async def overlay_socket(ws: WebSocket, client_type: str, room_id: str) -> None:
    if client_type not in ("room", "customizer", "overlay"):
        await ws.close(code=1008, reason="unknown client type")
        return
    room = get_room(room_id)
    if not room:
        await ws.close(code=1008, reason="unknown room")
        return
    await ws.accept()
    clients[room_id].add(ws)
    try:
        await ws.send_text(json.dumps({"type": "config", "config": page_config(room["config"])}, ensure_ascii=False))
        await ws.send_text(json.dumps(status_frame(room), ensure_ascii=False))
        while True:
            message = await ws.receive_text()
            try:
                frame = json.loads(message)
            except Exception:
                continue
            if not isinstance(frame, dict):
                continue
            if frame.get("type") == "ping":
                await ws.send_text('{"type":"pong"}')
            elif frame.get("type") == "topChatters":
                await ws.send_text(json.dumps({
                    "type": "topChatters",
                    "chatters": top_chatters(room_id, int(frame.get("limit") or 10)),
                }, ensure_ascii=False))
    except WebSocketDisconnect:
        pass
    finally:
        clients[room_id].discard(ws)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="info")
