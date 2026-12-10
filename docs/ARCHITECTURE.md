# Architecture

How Seat Tracker is built and why. For orientation see [ONBOARDING](./ONBOARDING.md);
for exact rules and numbers see [SYSTEM_REFERENCE](./SYSTEM_REFERENCE.md); for the
wire formats see [API](./API.md).

## 1. System overview

```
                ┌──────────────────── docker compose (production) ─────────────────────┐
 Browser        │                                                                      │
 (phone)  HTTPS │  ┌─────────────┐  HTTP   ┌──────────────────────────────┐  SQL  ┌────┐ │
 ───────────────┼─▶│ cloudflared │────────▶│ web: Daphne (ASGI)           │──────▶│ db │ │
  Cloudflare    │  │  (tunnel)   │  + WS   │  ├─ Django views (HTTP)       │       │ PG │ │
  edge          │  └─────────────┘         │  ├─ Channels consumer (WS)    │       │ 18 │ │
                │   network: default       │  ├─ WhiteNoise (/static/)     │       └────┘ │
                │                          │  └─ in-memory channel layer   │  network: db │
                │                          └──────────────────────────────┘              │
                └──────────────────────────────────────────────────────────────────────┘
```

- **Daphne** serves both HTTP and websockets from one process (`config/asgi.py`).
- **cloudflared** (production only) opens an outbound tunnel to Cloudflare. No host ports are
  published, and the tunnel container cannot reach the database (separate networks).
- **Local development** runs the same ASGI app via `manage.py runserver`
  (Daphne is first in `INSTALLED_APPS`): on the host with SQLite, or through
  `compose.yaml` with PostgreSQL.

## 2. Request handling

`config/asgi.py` routes by protocol:

```
ProtocolTypeRouter
├── "http"      → Django ASGI app → middleware → config/urls.py → core/urls.py → views
└── "websocket" → AllowedHostsOriginValidator → SessionMiddlewareStack
                  → URLRouter(core/routing.py) → SeatConsumer
```

HTTP middleware order: Security → **WhiteNoise** → Session → Common → CSRF →
Auth → Messages → Clickjacking.

## 3. UI model: the URL is the UI state

There is exactly one page, `/`. Everything visible is derived on the server from:

1. the **query string**: `seats` (filter), `seat` (selected seat), and one-shot
   flags `booked`, `canceled`, `extended`;
2. the **database**: seats and their bookings;
3. the **session**: who "me" is, and whether I declined the extend prompt.

`floor_plan()` in `src/core/views.py` computes per-seat display state and picks
at most one **sheet** (bottom dialog). Actions are HTML forms that POST, change the
database and redirect (POST/redirect/GET) to `/` with the right query string.
Links rebuild the query with Django's `{% querystring %}` tag, clearing one-shot
flags so they don't stick.

Why: no client-side state to sync, every screen can be linked to and tested with
a plain GET, and it works without JavaScript except for the live parts.

The JavaScript that exists (inline in `floor_plan.html`):

| Script | Purpose |
|--------|---------|
| Countdown | Ticks the `MM:SS` timer in the booking bar, starting from the server's remaining seconds. |
| Websocket client | Applies pushed seat states in place, and reloads when your own booking or the open sheet's seat changed. |
| Reload timer | Navigates to a clean `/` when the extend prompt is due, or when the booking ends. |
| Zoom button | Toggles a CSS class that scales the floor plan. |

## 4. Data model

```
Table 1 ──── * Seat
───────────    ──────────────────────────────────────────────
id             id
name           table_id      → Table
kind (4|5|big) number        unique, public "Seat 18"
               row, col      grid position (unique together)
               is_occupied   staff flag
               booked_by     session key of the booker ("" = none)
               booked_until  booking expiry (NULL = none)
```

- A booking is **two columns on Seat**, not a separate table: at most one active
  booking per seat, and history isn't needed.
- **Validity is time-based:** booked ⇔ `booked_until > now`. Expired rows are
  ignored rather than deleted (lazy expiry); they get cleared when the owner is
  shown the "ended" notice, rebooks, or someone else books the seat.
- Seat state for a viewer is computed in one place, `Seat.state_for(session_key, now)`:
  `mine` / `taken` / `free`.

Layout data (which seats exist, their rows, columns and kinds) is in
`src/core/layout.py` and is inserted by migration `0002_seed_layout`; `0003`
adds and backfills the `number` field.

## 5. Concurrency and correctness

- **Booking is a conditional UPDATE**: `UPDATE … WHERE pk=? AND is_occupied=false
  AND (booked_until IS NULL OR booked_until <= now OR booked_by = me)`. If two
  people race, exactly one row update succeeds; the loser is redirected to the
  "taken" sheet. No locks or read-then-write.
- **One booking per session**: inside the same transaction, any other seats
  booked by the session are released.
- **Cancel / extend** are UPDATEs restricted to `booked_by = me AND booked_until > now`,
  so nobody can affect someone else's booking.
- Views use `QuerySet.update()`, which **does not fire model signals**, so views
  call `notify_seats_changed()` explicitly. Admin saves go through
  `Model.save()` → `post_save` signal → notify.

## 6. Realtime design

```
  writer (view / admin save)                       every connected browser
  ─────────────────────────                        ───────────────────────
  UPDATE seat …                                    WebSocket /ws/seats/
  notify_seats_changed()                                  ▲
    └─ transaction.on_commit ─▶ group_send("seats",       │ {"seats": {...}}
                                 {"type": "seats.changed"})│
                                        │                 │
                                        ▼                 │
                              SeatConsumer.seats_changed ─┘
                              → SELECT seats → state_for(my session)
                              → schedule timer for next expiry
```

Decisions:

- **Broadcast a nudge, not data.** States differ per viewer (`mine` vs `taken`),
  so each consumer builds its own snapshot.
- **Full snapshots, not deltas.** 57 seats is a few hundred bytes. Snapshots make
  reconnects trivial: the server sends one on connect.
- **Expiry has no write**, so no one would announce it. Each consumer sets an
  asyncio timer for the earliest future `booked_until` and resends at that moment.
  Extending a booking notifies, so timers move.
- **Send after commit** (`on_commit`) so consumers never read uncommitted state.
- **Channel layer:** in-memory, so fan-out works within **one process only**.
  Multiple processes or hosts need `channels-redis` (see [OPERATIONS § Scaling](./OPERATIONS.md#35-scaling)).
- **Read-only consumer:** it only SELECTs. This matters because loading the page
  (`GET /`) has one side effect, clearing your expired booking after showing
  "session ended", and the socket must not consume that notice.

## 7. Configuration and secrets

`config/settings.py` reads everything from environment variables, loading
`.env` first (real environment wins). Any variable `NAME` may instead be given
as `NAME_FILE=/path`, which reads the file. That is how Docker secrets
(`/run/secrets/*`) reach Django without ever being environment variables.
Database: PostgreSQL if `POSTGRES_HOST` is set, else SQLite. All options:
[OPERATIONS § Configuration reference](./OPERATIONS.md#configuration-reference).

## 8. Container design

- **Image** (`Dockerfile`): two-stage. The build stage installs locked
  dependencies with uv (no dev group) and runs `collectstatic`. The runtime stage
  is `python:3.14-slim` with a non-root user `app` (uid 10001), a writable
  `/app/data` for SQLite, and a `HEALTHCHECK` on `/healthz`.
- **Entrypoint** (`docker/entrypoint.sh`): `wait_for_db` (DNS + connect, with
  timeout) → `migrate` (unless `SKIP_MIGRATE=1`) → `exec` CMD (Daphne with
  `--proxy-headers`).
- **Compose** is split in two. `compose.yaml` is the dev stack, usable without any
  setup; `compose.prod.yaml` holds production overrides merged on top of it. On
  the server `COMPOSE_FILE` in `.env` selects both. The project names differ
  (`seat-tracker-dev`, `seat-tracker`), so starting the wrong stack can't touch
  the other's containers or data.

Development (`compose.yaml`):

| Service | Image | Published on | Notes |
|---------|-------|--------------|-------|
| `web` | built here | `WEB_BIND:WEB_PORT` (`127.0.0.1:8000`) | `runserver`; `src/` and `config/` mounted read-only. Healthcheck repeated here (Podman drops image healthchecks). |
| `db` | `postgres:18-alpine` | `127.0.0.1:DB_PORT` (`5432`) | Same `POSTGRES_*` variables as `web`. Volume `pgdata`. `pg_isready` healthcheck. |

Production (with `compose.prod.yaml`), which drops the dev ports, mounts, command
and environment:

| Service | Image | Networks | Notes |
|---------|-------|----------|-------|
| `web` | built here | `default`, `db` | Daphne. No published ports. File secrets. |
| `db` | `postgres:18-alpine` | `db` | Profile `bundled-db`. No published ports. |
| `tunnel` | `cloudflare/cloudflared:2026.11.2` | `default` | Token via `TUNNEL_TOKEN_FILE`. Starts after `web` is healthy. |

- **Separate DB container:** the `db` network's name and `external` flag come from
  `.env`, so `web` can join another stack's network, where that DB's container
  name resolves. `wait_for_db` reports whether it's waiting on DNS or on the
  server.

## 9. Project tree

```
seat-tracker/
├── README.md                   quick start
├── docs/                       you are here (start at ONBOARDING.md)
├── pyproject.toml              deps (uv); dev group: playwright
├── uv.lock                     locked versions
├── manage.py
├── .env.example                dev settings; copy to .env
├── .env.prod.example           production settings; copy to .env on the server
├── .gitignore / .dockerignore  .env, secrets/, DBs, staticfiles/ stay out
├── Dockerfile                  two-stage image, non-root, healthcheck
├── compose.yaml                dev stack: web (runserver) + db
├── compose.prod.yaml           prod overrides: daphne, tunnel, file secrets
├── docker/
│   ├── entrypoint.sh           wait_for_db → migrate → exec CMD
│   ├── healthcheck.py          GET /healthz with an allowed Host header
│   └── init-secrets.sh         creates secrets/* (+ SELinux labels)
├── config/                     the Django project
│   ├── settings.py             env/.env/_FILE loading, DB choice, static, channels
│   ├── urls.py                 /admin/ + core.urls
│   ├── asgi.py                 HTTP + websocket routing (production entry point)
│   └── wsgi.py                 unused (kept by Django's template)
└── src/core/                   the only app (src/ is put on sys.path by settings)
    ├── models.py               Table, Seat (+ is_booked, state_for)
    ├── views.py                floor_plan, book/cancel/extend, healthz
    ├── urls.py                 HTTP routes
    ├── consumers.py            SeatConsumer: snapshots + expiry timers
    ├── routing.py              websocket routes
    ├── realtime.py             notify_seats_changed() (on_commit group_send)
    ├── signals.py              post_save/post_delete on Seat → notify
    ├── layout.py               floor plan definition + seed()
    ├── admin.py                Table (with seat inline), Seat (editable occupied)
    ├── apps.py                 connects signals in ready()
    ├── management/commands/
    │   └── wait_for_db.py      resolve DB host + connect, with timeout
    ├── templatetags/
    │   └── core_extras.py      |mmss filter (seconds → "MM:SS")
    ├── migrations/
    │   ├── 0001_initial.py     Table, Seat
    │   ├── 0002_seed_layout.py inserts the default 57-seat layout
    │   └── 0003_seat_booking.py number (backfilled), booked_by, booked_until
    ├── templates/core/
    │   ├── floor_plan.html     the page: banner, floor, sheets, scripts
    │   └── _seat.html          one seat link (classes, data-* for live updates)
    ├── static/core/
    │   ├── style.css           all styling (CSS variables at :root)
    │   └── assets/             mascot PNGs (placeholders, see SYSTEM_REFERENCE)
    ├── tests.py                views and booking rules
    ├── tests_ws.py             websocket consumer
    ├── tests_config.py         settings helpers, wait_for_db, docker/compose files
    └── tests_browser.py        Playwright: phone layout + two-browser live updates
```

## 10. Trade-offs to know

| Choice | Benefit | Cost / when to revisit |
|--------|---------|------------------------|
| Session-based identity | Zero sign-up friction | Clearing cookies loses the booking. Add auth if you need accountability. |
| Booking columns on `Seat` | Simple, atomic | No booking history or analytics. Add a `Booking` table if needed. |
| Lazy expiry | No scheduler or worker | Expired rows linger until touched (harmless). |
| In-memory channel layer | No Redis to run | One process only. |
| Server-rendered sheets + reloads | Little JS, linkable state | Full page loads on actions. |
| Polling replaced by websockets | Instant updates, less load | Needs an ASGI server and a sticky connection through proxies (Cloudflare supports it). |
