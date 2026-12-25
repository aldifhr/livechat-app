# StreamKit

Live chat overlays for streaming, plus a dashboard for building and running them.

Two parts, each building from its own directory. The repo root has no manifest.

| Part | What it is | Stack |
|---|---|---|
| `backend/` | Rooms, TikTok watcher, RPC, overlay WebSockets | Python + FastAPI + PostgreSQL |
| `frontend/` | Dashboard, overlay builder, overlay pages | Next.js 16 + React 19 |

## Layout

```
.
├── backend/          Python backend, split by responsibility.
├── frontend/         Next.js dashboard.
├── shared/           Cross-app TypeScript contracts, imported via `@shared`.
├── bench/            Workload, smoke and contract checks.
├── deploy/           systemd units + nginx config.
└── scripts/          deploy-frontend.sh, backup-rooms.sh.
```

### Backend

One process owns everything: rooms, events, sessions and logs in PostgreSQL,
the TikTok socket, and WebSocket fan-out. The production unit is
`streamkit-backend.service`.

| File | Responsibility |
|---|---|
| `backend/main.py` | FastAPI app, routes, lifespan |
| `backend/rpc.py` | Method-style RPC dispatch (`rooms:list`, ...) |
| `backend/db.py` | Pool, schema, queries |
| `backend/frames.py` | Overlay frame contract |
| `backend/state.py` | In-memory room state |
| `backend/watcher.py` | TikTok live watcher and viewer polling |
| `backend/config.py` | Settings and logging |
| `backend/auth.py` | Token check |
| `backend/tests/` | pytest suite |

```bash
cd backend
.venv/bin/python -m pytest -q
```

### Frontend

```bash
cd frontend
npm install
npm run dev          # :5184
npm run build && npm start
npm run typecheck
npm test
```

The Next server acts as the browser's gateway: `/api/backend/[...path]`
forwards RPC calls to `POST /rpc` on the backend, and the connect/disconnect
paths to the backend REST endpoints. `src/proxy.ts` gates the dashboard with
the session cookie. The backend additionally requires `STREAMKIT_TOKEN` on
privileged calls.

### API

| Method | Endpoint | Notes |
|---|---|---|
| `POST` | `/rpc` | Method-style RPC |
| `GET` | `/health` | Liveness, active rooms, WebSocket count |
| `POST` | `/api/room-connect-by-username` | Connect by handle |
| `POST` | `/api/room-connect/{room_id}` | Connect by TikTok room id |
| `POST` | `/api/connect`, `/api/disconnect` | Connection control |
| `WS` | `/ws/{client_type}/{room_id}` | Event stream |

### Env

| Name | Meaning |
|---|---|
| `STREAMKIT_DB_URL` | PostgreSQL connection string |
| `STREAMKIT_TOKEN` | Shared token for privileged calls |
| `STREAMKIT_PY_PORT` | Backend port, default `8004` |
| `STREAMKIT_API_URL` | Loopback backend URL for the Next server |
| `BACKEND_ORIGIN` | Public backend origin for browser WebSockets |
| `SIGN_API_KEY` | Euler Stream sign-server key for TikTok connections |
| `STREAMKIT_DASHBOARD_PASSWORD_HASH` | Dashboard password hash |
| `STREAMKIT_DASHBOARD_USER` | Account name, default `admin` |
| `STREAMKIT_SESSION_SECRET` | Session signing key |
| `STREAMKIT_SESSION_DAYS` | Session lifetime, default `7` |
| `STREAMKIT_ENV_FILE` | File the change-password route rewrites |
| `STREAMKIT_TTS_LANG` | Google TTS language for docks, default `id` |
| `PRODUCT_NAME`, `TAGLINE` | Wordmark and tagline |

### Overlay

Four standalone pages in `frontend/public/overlay/`: `chat-overlay.html`,
`top-chatter.html`, `cat-overlay.html`, `like-target.html`. In production nginx
serves them from `/var/www/streamtools/overlay/` so OBS keeps working while the
dashboard restarts. Styling arrives over the socket as a `config` frame,
translated by `pageConfig()` in `backend/frames.py`. `shared/overlay.ts` is the
single source for style defaults, bounds and key translation.

### Deploy

One VPS behind nginx.

```bash
scripts/deploy-frontend.sh   # build, stage overlays, restart, assert
scripts/backup-rooms.sh      # pg_dump, 14-day prune
```

| Unit | Role |
|---|---|
| `streamkit-backend.service` | Python backend + WebSocket fan-out, port 8004 |
| `livechat-web.service` | Next dashboard, port 5184 |
| `streamkit-rooms-backup.service` / `.timer` | Daily database backup |

nginx serves overlays from disk and proxies `/ws/` to the backend outside the
dashboard session gate.
