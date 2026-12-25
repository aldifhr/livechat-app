"""Overlay frame shapes and stored-config translation."""

from __future__ import annotations

from typing import Any

STATUS_KEYS = {
    "overlaySize": "size",
    "overlayNameColour": "nameColour",
    "overlayTextColour": "textColour",
    "overlayBg": "background",
    "overlayMax": "max",
    "overlayDelay": "delay",
    "overlayFont": "font",
    "overlayPosition": "position",
    "overlayMaxWidth": "maxWidth",
    "overlayBubbleOpacity": "bubbleOpacity",
    "overlayGiftColour": "giftColour",
    "overlayTitle": "title",
    "overlayTitleColour": "titleColour",
    "catPalette": "pal",
    "catChonk": "chonk",
    "likeTarget": "likeTarget",
    "likeTitle": "likeTitle",
    "likeSize": "likeSize",
    "likeBarColour": "likeBarColour",
    "likeTextColour": "likeTextColour",
    "likePosition": "likePosition",
}


def page_config(config: dict | None) -> dict:
    return {page: config[key] for key, page in STATUS_KEYS.items() if config and key in config}


def status_frame(room: dict) -> dict:
    frame: dict[str, Any] = {
        "type": "status",
        "connected": bool(room.get("connected")),
        "message": room.get("statusMessage") or ("Connected" if room.get("connected") else "Offline"),
    }
    for flag in ("connecting", "waiting", "liveEnded"):
        if room.get(flag):
            frame[flag] = True
    frame["viewers"] = int(room.get("viewers") or 0)
    return frame


def user_info(user: Any) -> dict:
    if not user:
        return {}
    nickname = str(getattr(user, "nickname", "") or "").strip()
    uid = str(getattr(user, "unique_id", "") or getattr(user, "id", "") or "").strip()
    avatar = ""
    for attr in ("avatar_thumb", "avatar_medium", "avatar_large", "avatar"):
        model = getattr(user, attr, None)
        urls = getattr(model, "url_list", None) if model else None
        if urls:
            avatar = str(urls[0])
            break
    return {"user": nickname or uid, "userId": uid or nickname, "avatar": avatar}


FRAME_BUILDERS = {
    "alert": lambda a: {"type": "alert", "text": a.get("text") or "Alert"},
    "notice": lambda a: {"type": "notice", "text": a.get("text") or ""},
    "intro": lambda a: {"type": "intro", "title": a.get("title") or ""},
    "comment": lambda a: {"type": "comment", "user": a.get("user") or "", "text": a.get("text") or ""},
    "like": lambda a: {"type": "like", "user": a.get("user") or "", "count": int(a.get("count") or 1)},
    "gift": lambda a: {"type": "gift", "user": a.get("user") or "", "giftName": a.get("title") or "Gift",
                       "count": int(a.get("count") or 1), "diamonds": int(a.get("diamonds") or 0)},
    "viewers": lambda a: {"type": "viewers", "count": int(a.get("count") or 0)},
}


def trigger_frame(args: dict) -> dict:
    kind = str(args.get("kind") or "alert")
    builder = FRAME_BUILDERS.get(kind, FRAME_BUILDERS["alert"])
    return builder(args)
