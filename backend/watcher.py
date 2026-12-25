"""TikTok LIVE watcher and viewer-count polling."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
from TikTokLive import TikTokLiveClient
from TikTokLive.events import (
    CommentEvent,
    ConnectEvent,
    DisconnectEvent,
    FollowEvent,
    GiftEvent,
    JoinEvent,
    LikeEvent,
    LiveEndEvent,
)

from .config import log, now_ms
from .frames import user_info
from .state import persist_and_broadcast, set_room_status, watchers, write_log

async def fetch_watch_count(room_id: str) -> int | None:
    """TikTok's own live "watching" number, or None when the call fails."""
    try:
        async with httpx.AsyncClient(
            timeout=10,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"},
        ) as hc:
            response = await hc.get(
                "https://webcast.tiktok.com/webcast/room/info/",
                params={
                    "aid": "1988", "app_name": "tiktok_web",
                    "device_platform": "web_pc", "app_language": "en",
                    "browser_language": "en-GB", "browser_name": "Mozilla",
                    "browser_online": "true", "browser_platform": "Win32",
                    "browser_version": "5.0 (Windows NT 10.0; Win64; x64)",
                    "cookie_enabled": "true", "focus_state": "true",
                    "from_page": "user", "screen_height": "1080",
                    "screen_width": "1920", "tz_name": "Asia/Jakarta",
                    "webcast_language": "en", "room_id": str(room_id),
                },
            )
            stats = (response.json().get("data") or {}).get("stats") or {}
            raw = stats.get("watch_user_count")
            return max(0, int(raw)) if isinstance(raw, (int, float)) else None
    except Exception:
        return None


class Watcher:
    """One TikTokLive client per room, with exponential reconnect while desired."""

    def __init__(self, room_id: str, username: str):
        self.room_id = room_id
        self.username = username
        self.client = TikTokLiveClient(unique_id=username.lstrip("@"))
        self.running = True
        self.attempts = 0
        self.task: asyncio.Task | None = None
        self._viewer_task: asyncio.Task | None = None
        self._last_viewers: int | None = None
        self._wire()

    def _wire(self) -> None:
        client = self.client

        @client.on(ConnectEvent)
        async def on_connect(_event: Any) -> None:
            self.attempts = 0
            log.info("@%s connected", self.username)
            write_log("info", "watcher", f"@{self.username} connected")
            self._start_viewer_poll()
            set_room_status(
                self.room_id, connected=True, connecting=False, waiting=False,
                live_ended=False, session_start=now_ms(),
                message=f"Connected to @{self.username}",
            )
            await self._emit_intro()

        @client.on(DisconnectEvent)
        async def on_disconnect(_event: Any) -> None:
            log.warning("@%s disconnected", self.username)
            write_log("warning", "watcher", f"@{self.username} disconnected")
            set_room_status(
                self.room_id, connected=False, connecting=self.running, viewers=0,
                live_ended=False, message=f"Disconnected from @{self.username}",
            )
            if self.running:
                self.schedule_reconnect("socket dropped")

        @client.on(LiveEndEvent)
        async def on_end(_event: Any) -> None:
            log.info("@%s stream ended", self.username)
            write_log("info", "watcher", f"@{self.username} stream ended")
            self.running = False
            set_room_status(
                self.room_id, connected=False, connecting=False, live_ended=True, viewers=0,
                desired=False, message=f"@{self.username} is no longer live",
            )
            watchers.pop(self.room_id, None)

        @client.on(CommentEvent)
        async def on_comment(event: Any) -> None:
            info = user_info(getattr(event, "user", None))
            if not info["user"]:
                return
            text = str(getattr(event, "content", "") or "")
            await persist_and_broadcast(self.room_id, "comment", {
                "type": "comment", **info, "text": text,
            }, info)

        @client.on(GiftEvent)
        async def on_gift(event: Any) -> None:
            info = user_info(getattr(event, "user", None))
            gift = getattr(event, "gift", None)
            if not info["user"] or not gift:
                return
            name = str(getattr(gift, "name", "") or "Gift")
            image = getattr(gift, "image", None)
            urls = getattr(image, "url_list", None) if image else None
            gift_image = urls[0] if urls else ""
            diamonds_per = int(getattr(gift, "diamond_count", 0) or 0)
            count = int(getattr(event, "repeat_count", 0) or getattr(event, "combo_count", 1) or 1)
            repeat_end = int(getattr(event, "repeat_end", 1) or 0)
            await persist_and_broadcast(self.room_id, "gift", {
                "type": "gift", **info, "giftName": name, "giftImage": gift_image,
                "giftId": int(getattr(gift, "id", 0) or 0),
                "count": count, "diamonds": diamonds_per * count if repeat_end else 0,
            }, info)

        @client.on(JoinEvent)
        async def on_join(event: Any) -> None:
            info = user_info(getattr(event, "user", None))
            if info["user"]:
                await persist_and_broadcast(self.room_id, "join", {"type": "join", **info}, info)

        @client.on(LikeEvent)
        async def on_like(event: Any) -> None:
            info = user_info(getattr(event, "user", None))
            if info["user"]:
                await persist_and_broadcast(self.room_id, "like", {
                    "type": "like", **info,
                    "count": int(getattr(event, "count", 0) or getattr(event, "like_count", 1) or 1),
                    "totalLikes": int(getattr(event, "total", 0) or 0),
                }, info)

        @client.on(FollowEvent)
        async def on_follow(event: Any) -> None:
            await persist_and_broadcast(self.room_id, "follow", {"type": "follow"})

    async def _emit_intro(self) -> None:
        info = {"user": self.username, "userId": self.username, "avatar": ""}
        await persist_and_broadcast(self.room_id, "intro", {
            "type": "intro", **info, "title": f"@{self.username} went live",
        }, info)

    def schedule_reconnect(self, reason: str) -> None:
        if not self.running or (self.task and not self.task.done()):
            return
        self.attempts += 1
        delay = min(5 * self.attempts, 60)
        log.warning("@%s reconnect in %ss (%s)", self.username, delay, reason)
        self.task = asyncio.create_task(self._reconnect(delay))

    async def _reconnect(self, delay: float) -> None:
        await asyncio.sleep(delay)
        if not self.running:
            return
        set_room_status(self.room_id, connected=False, connecting=True, message=f"Reconnecting to @{self.username}…")
        try:
            await self.client.connect()
        except Exception as exc:
            log.warning("@%s reconnect failed: %s", self.username, exc)
            offline = any(word in str(exc).lower() for word in ("offline", "not live", "no live"))
            set_room_status(
                self.room_id, connected=False, connecting=True, waiting=offline, viewers=0,
                message=f"@{self.username} is not live yet" if offline else f"Could not connect to @{self.username}",
            )
            self.schedule_reconnect("still offline")

    async def start(self) -> None:
        set_room_status(self.room_id, connected=False, connecting=True, waiting=False,
                        live_ended=False, message=f"Connecting to @{self.username}")
        try:
            await self.client.connect()
        except Exception as exc:
            log.warning("@%s initial connect failed: %s", self.username, exc)
            offline = any(word in str(exc).lower() for word in ("offline", "not live", "no live"))
            set_room_status(
                self.room_id, connected=False, connecting=True, waiting=offline, viewers=0,
                message=f"@{self.username} is not live yet" if offline else f"Could not connect to @{self.username}",
            )
            self.schedule_reconnect("initial connect failed")

    def _start_viewer_poll(self) -> None:
        if self._viewer_task and not self._viewer_task.done():
            return
        self._viewer_task = asyncio.create_task(self._poll_viewers())

    async def _poll_viewers(self) -> None:
        while self.running:
            rid = getattr(self.client, "room_id", None)
            count = await fetch_watch_count(str(rid)) if rid else None
            if count is not None and count != self._last_viewers:
                self._last_viewers = count
                set_room_status(self.room_id, viewers=count)
                await persist_and_broadcast(self.room_id, "viewers", {"type": "viewers", "count": count})
            await asyncio.sleep(15)

    async def stop(self) -> None:
        self.running = False
        if self.task:
            self.task.cancel()
        if self._viewer_task:
            self._viewer_task.cancel()
        try:
            await self.client.disconnect()
        except Exception:
            pass
