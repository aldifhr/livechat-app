"""Runtime settings for the StreamKit backend."""

from __future__ import annotations

import logging
import os
import time

log = logging.getLogger("streamkit")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)

DATABASE_URL = os.environ.get("STREAMKIT_DB_URL", "postgresql://streamkit@localhost/streamkit")
API_TOKEN = os.environ.get("STREAMKIT_TOKEN", "").strip()
PORT = int(os.environ.get("STREAMKIT_PY_PORT", "8004"))
AUTO_ROOM_QUOTA = 20


def now_ms() -> int:
    return int(time.time() * 1000)
