"""Shared-token authentication for backend calls."""

from __future__ import annotations

import hmac

from fastapi import Request

from .config import API_TOKEN

def authorized(request: Request, args: dict | None = None) -> bool:
    supplied = request.headers.get("x-streamkit-token", "")
    if not supplied and args:
        supplied = str(args.get("token", "") or "")
    return bool(API_TOKEN) and hmac.compare_digest(supplied, API_TOKEN)
