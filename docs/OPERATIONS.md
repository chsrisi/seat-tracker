# Operations

How to run Seat Tracker in every mode, every configuration option, and how to
fix common problems. Background on the moving parts: [ARCHITECTURE](./ARCHITECTURE.md).
Running the test suites: [TESTING](./TESTING.md).

| Mode | Database | Server | Section |
|------|----------|--------|---------|
| Dev, local | SQLite | `runserver` (Daphne) | [1](#1-local-development-no-docker) |
| Dev, Docker Compose | PostgreSQL 18 | `runserver` (Daphne) | [2](#2-development-with-docker-compose) |
| Prod, Docker Compose | PostgreSQL 18 (bundled or separate) | Daphne + Cloudflare tunnel | [3](#3-production-with-docker-compose) |
| Prod, local (no Docker) | PostgreSQL | Daphne behind your proxy | [4](#4-production-without-docker) |

| File | Purpose |
|------|---------|
| `.env.example` | Dev template; copy to `.env`. |
| `.env.prod.example` | Production template; copy to `.env` on the server. |
| `compose.yaml` | Dev stack, complete on its own. |
| `compose.prod.yaml` | Production overrides, merged on top of `compose.yaml`. |

**Requirements:** Python 3.14 and [uv](https://docs.astral.sh/uv/) for local
modes. Docker with Compose v2.24.4+ (or Podman, see [§ Podman](#podman)) for
container modes; older versions don't know the `!reset`/`!override` tags.

---

## 1. Local development (no Docker)

```sh
cp .env.example .env
uv sync                                 # installs deps incl. dev (Playwright)
uv run python manage.py migrate         # creates db.sqlite3 and seeds 57 seats
uv run python manage.py createsuperuser # optional, for /admin/
uv run python manage.py runserver       # http://localhost:8000 (HTTP + websockets)
```

- `.env.example` sets `DJANGO_DEBUG=true` (which also provides a development
  secret key) and allows `localhost` and `127.0.0.1`.
- Another port: `runserver 8080`.
- Leave `POSTGRES_HOST` unset to use SQLite (`db.sqlite3`, or `SQLITE_PATH`).
- Testing on a phone on your LAN: `runserver 0.0.0.0:8000` and add your
  machine's IP to `DJANGO_ALLOWED_HOSTS`.
- Reset the data: delete `db.sqlite3` and run `migrate` again.

## 2. Development with Docker Compose

```sh
docker compose up --build               # http://localhost:8000
docker compose exec web python manage.py createsuperuser   # optional, for /admin/
```

- Runs `web` and `db` (PostgreSQL 18) as project `seat-tracker-dev`. No `.env`,
  secrets or tunnel needed.
- `src/` and `config/` are mounted read-only into the container and `runserver`
  reloads on edits. Rebuild (`--build`) after changing dependencies or `docker/`.
- **Ports:** set in `.env` (or inline: `WEB_PORT=8080 docker compose up`):

  | Variable | Default | |
  |----------|---------|-|
  | `WEB_PORT` | `8000` | Host port of the app. |
  | `WEB_BIND` | `127.0.0.1` | Host address of the app. `0.0.0.0` to test from a phone; also add your machine's IP to `DJANGO_ALLOWED_HOSTS`. |
  | `DB_PORT` | `5432` | Host port of the database, always on `127.0.0.1`. Change it if you already run a PostgreSQL. |

  Inside the containers the ports stay 8000 and 5432.
- **Database settings:** `web` and `db` both read `POSTGRES_DB`, `POSTGRES_USER`
  and `POSTGRES_PASSWORD` from `.env` (defaults `seat_tracker`, `seat_tracker`,
  `dev`). PostgreSQL only applies them when the volume is first created.
- **Reset the data:** `docker compose down -v` (deletes the dev database volume).
- **Personal tweaks** can go in `compose.override.yaml`, which Compose merges into
  the dev stack automatically (not into production). It can't adjust `tunnel`,
  which doesn't exist in dev.

To try the image itself without Compose (Daphne, SQLite in a volume):

```sh
docker build -t seat-tracker .
docker run --rm -p 127.0.0.1:8000:8000 -e DJANGO_DEBUG=true \
  -v seat-tracker-data:/app/data seat-tracker
```

## 3. Production with Docker Compose

`compose.prod.yaml`, merged on top of `compose.yaml`, runs three services: `web`
(the app), `db` (PostgreSQL 18) and `tunnel` (cloudflared). No ports are
published; traffic arrives only through the Cloudflare tunnel.

> **Run `docker compose` from the repo root.** The production `.env` sets
> `COMPOSE_FILE=compose.yaml:compose.prod.yaml`, which is what makes plain
> `docker compose …` use the production stack. From a subdirectory Compose finds
> `compose.yaml` but not that `.env`, and acts on the dev stack
> (`seat-tracker-dev`) instead. `docker compose config | head -1` shows which
> one you're on: production is `name: seat-tracker`.

### 3.1 First deployment

1. **Create a tunnel** in Cloudflare Zero Trust → *Networks → Tunnels* →
   *Create tunnel* (type *Cloudflared*). Copy its **token**.
2. **Add a public hostname** to the tunnel, e.g. `seats.example.com`, with
   service **`http://web:8000`**. Websockets work through tunnels without extra
   settings.
3. **Configure:**
   ```sh
   cp .env.prod.example .env
   $EDITOR .env    # DJANGO_ALLOWED_HOSTS=seats.example.com
                   # DJANGO_CSRF_TRUSTED_ORIGINS=https://seats.example.com
   ```
4. **Create secrets:**
   ```sh
   ./docker/init-secrets.sh    # generates the Django key and DB password; asks for the tunnel token
   ```
5. **Start:**
   ```sh
   docker compose up -d --build
   docker compose ps                     # web should become "healthy"
   docker compose exec web python manage.py createsuperuser
   ```

Startup order: `db` healthy → `web` (waits for DB, migrates, serves) healthy →
`tunnel` connects.

### 3.2 Secrets

Docker file secrets, one file each in `secrets/` (gitignored, excluded from
the image):

| File | Used by | As |
|------|---------|----|
| `secrets/django_secret_key` | web | `DJANGO_SECRET_KEY_FILE=/run/secrets/django_secret_key` |
| `secrets/postgres_password` | web, db | `POSTGRES_PASSWORD_FILE=/run/secrets/postgres_password` |
| `secrets/cloudflared_token` | tunnel | `TUNNEL_TOKEN_FILE=/run/secrets/cloudflared_token` |

`init-secrets.sh` never overwrites an existing file. It sets the folder to
`700` and the files to `644`. The files must be readable because Compose
bind-mounts them as-is and the containers run as their own users (app: 10001,
cloudflared: 65532); the `700` folder keeps other host users out. On SELinux
hosts it also runs `chcon -t container_file_t`. If you create or replace files
by hand, repeat both:

```sh
chmod 644 secrets/*
chcon -R -t container_file_t secrets   # SELinux hosts only
```

### 3.3 Using a separate database container

If PostgreSQL already runs in another container or stack, don't start the
bundled one; join that container's Docker network instead, so its name resolves.

**If the bundled database has ever run, remove its container first**, before
editing `.env` (the volume and its data are kept):

```sh
docker compose --profile bundled-db down
```

A plain `docker compose down` skips `db` once its profile is off, so it would
keep running. Then change **all** of these:

```ini
# .env
# Empty: the bundled "db" service is not started.
COMPOSE_PROFILES=
# That container's name/alias on DB_NETWORK.
POSTGRES_HOST=postgres
# See `docker network ls`.
DB_NETWORK=otherstack_default
DB_NETWORK_EXTERNAL=true
POSTGRES_DB=seat_tracker
POSTGRES_USER=seat_tracker
```

`COMPOSE_PROFILES` and `POSTGRES_HOST` must change together. With the profile off
but `POSTGRES_HOST=db`, the app silently uses a leftover bundled database, or
restarts in a loop on `DB host 'db' does not resolve` if there is none. And only
set `DB_NETWORK_EXTERNAL=true` with the profile off, or the bundled database joins
the other stack's network too.

Put that server's password in `secrets/postgres_password`, and make sure the
database and user exist. At startup, `wait_for_db` first waits for
`POSTGRES_HOST` to **resolve**, then for it to **accept connections**, logging
which one it's stuck on. It gives up after `DB_WAIT_TIMEOUT` seconds (default
60) and the container restarts.

A database on the host or another machine: set `POSTGRES_HOST` to its address
with `COMPOSE_PROFILES=`, and leave `DB_NETWORK*` unset (the stack creates its own `db` network).

### 3.4 Day-2 tasks

From the repo root:

| Task | Command |
|------|---------|
| Logs | `docker compose logs -f web` (or `db`, `tunnel`) |
| Deploy a new version | `git pull && docker compose up -d --build` (migrations run on start) |
| Django shell | `docker compose exec web python manage.py shell` |
| One-off command without migrating | `docker compose run --rm -e SKIP_MIGRATE=1 web python manage.py <cmd>` |
| Backup DB | `docker compose exec db sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' > backup.sql` |
| Restore DB | `docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" "$POSTGRES_DB"' < backup.sql` |
| Rotate Django key | replace `secrets/django_secret_key` and `docker compose up -d --force-recreate web` (logs everyone out, so bookings are orphaned until they expire) |
| Stop | `docker compose down` (add `-v` to also **delete the database volume**) |

### 3.5 Scaling

One `web` container runs one Daphne process with the **in-memory channel
layer**, so websocket fan-out only reaches sockets in that process. That is
plenty for a single venue. To run more processes or replicas, add Redis and set
`CHANNEL_LAYERS` to `channels_redis.core.RedisChannelLayer` in
`config/settings.py` (and `uv add channels-redis`).

### Podman

Works through Podman's Docker-compatible socket (dev or production):

```sh
systemctl --user start podman.socket
export DOCKER_HOST=unix:///run/user/$(id -u)/podman/podman.sock
docker compose up -d --build
```

Podman builds OCI images, which drop the Dockerfile `HEALTHCHECK`, so the
healthcheck is also defined in `compose.yaml`.

## 4. Production without Docker

```sh
uv sync --no-dev
export DJANGO_SECRET_KEY=… DJANGO_ALLOWED_HOSTS=seats.example.com \
       DJANGO_CSRF_TRUSTED_ORIGINS=https://seats.example.com DJANGO_BEHIND_PROXY=true \
       POSTGRES_HOST=localhost POSTGRES_PASSWORD=…       # or put these in .env
                                                         # (not .env.prod.example: that one is for Compose)
uv run python manage.py collectstatic --noinput
uv run python manage.py migrate
uv run daphne --bind 127.0.0.1 --port 8000 --proxy-headers config.asgi:application
```

Put a TLS proxy (nginx, Caddy, cloudflared…) in front of it that **forwards
websocket upgrades** for `/ws/` and sets `X-Forwarded-Proto`. Run Daphne under
a supervisor (systemd) so it restarts.

---

## Configuration reference

Read by `config/settings.py` from the environment, after loading `.env` from
the project root (real environment variables take precedence). **Any** variable
can be supplied as `NAME_FILE=/path/to/file` instead; the file's contents
(trimmed) are used. An unreadable `_FILE` stops startup with a clear error.
Booleans accept `1/true/yes/on` (case-insensitive); lists are comma-separated.

### Django

| Variable | Default | Description |
|----------|---------|-------------|
| `DJANGO_DEBUG` | `false` | Debug mode. Allows a built-in dev secret key and default local hosts. Never in production. |
| `DJANGO_SECRET_KEY` | none (required unless debug) | Signing key. In Compose: `secrets/django_secret_key`. |
| `DJANGO_ALLOWED_HOSTS` | debug: `localhost,127.0.0.1`; else none | Host names served. Also gates websocket origins. |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | none | Full origins (`https://seats.example.com`) allowed to POST. Needed behind HTTPS. |
| `DJANGO_BEHIND_PROXY` | `false` (Compose sets `true`) | Trust `X-Forwarded-Proto: https` from the proxy. |
| `DJANGO_SECURE_COOKIES` | `true` when not debug | Session and CSRF cookies only over HTTPS. Set `false` only for plain-HTTP testing. |
| `DJANGO_LOG_LEVEL` | `INFO` | Root log level (console). |

### Database

| Variable | Default | Description |
|----------|---------|-------------|
| `POSTGRES_HOST` | unset → SQLite | Set → PostgreSQL at this host. Dev Compose always uses `db`; production Compose requires it in `.env` (`db` = bundled). |
| `POSTGRES_PORT` | `5432` | Port the app connects to. Dev Compose always uses `5432`; for the published port see `DB_PORT`. |
| `POSTGRES_DB` | `seat_tracker` | Also used by the bundled `db` container. |
| `POSTGRES_USER` | `seat_tracker` | Also used by the bundled `db` container. |
| `POSTGRES_PASSWORD` | empty (dev Compose: `dev`) | In production use `POSTGRES_PASSWORD_FILE` (Compose does). |
| `SQLITE_PATH` | `./db.sqlite3` (image: `/app/data/db.sqlite3`) | SQLite file when `POSTGRES_HOST` is unset. |
| `DB_WAIT_TIMEOUT` | `60` | Seconds `wait_for_db` waits for DNS + connection at startup. |

### Container and Compose

| Variable | Default | Where | Description |
|----------|---------|-------|-------------|
| `SKIP_MIGRATE` | `0` | entrypoint | `1` = don't run `migrate` on start. |
| `WEB_PORT` | `8000` | dev Compose | Host port of the app. |
| `WEB_BIND` | `127.0.0.1` | dev Compose | Host address the app's port is published on. |
| `DB_PORT` | `5432` | dev Compose | Host port of the database, on `127.0.0.1`. |
| `COMPOSE_FILE` | unset (`.env.prod.example`: `compose.yaml:compose.prod.yaml`) | Compose | Which files make up the stack. Unset = dev. |
| `COMPOSE_PROFILES` | unset (`.env.prod.example`: `bundled-db`) | prod Compose | `bundled-db` = include the `db` service. Empty = external DB; change `POSTGRES_HOST` with it. |
| `DB_NETWORK` | `seat-tracker_db` | prod Compose | Name of the app↔DB network. |
| `DB_NETWORK_EXTERNAL` | `false` | prod Compose | `true` = join an existing network (separate DB container). Only with `COMPOSE_PROFILES=`. |

Compose always sets these for `web`, overriding `.env`:

- **Dev:** `DJANGO_DEBUG=true`, `POSTGRES_HOST=db`, `POSTGRES_PORT=5432`.
- **Production:** `DJANGO_SECRET_KEY_FILE`, `POSTGRES_PASSWORD_FILE`,
  `DJANGO_BEHIND_PROXY=true`.

### Tests only

| Variable | Description |
|----------|-------------|
| `SCREENSHOTS=<dir>` | Browser tests save a PNG per step ([TESTING](./TESTING.md)). |
| `DJANGO_ALLOW_ASYNC_UNSAFE` | Set automatically by the browser tests (Playwright runs an event loop). |

---

## Troubleshooting

| Symptom | Cause / fix |
|---------|-------------|
| `ImproperlyConfigured: Set DJANGO_SECRET_KEY…` | No key and not debug. Add `DJANGO_DEBUG=true` to `.env` (dev) or provide the secret. |
| `DJANGO_SECRET_KEY_FILE=…: Permission denied` | Secret file not readable by the container: `chmod 644 secrets/*`, and on SELinux `chcon -R -t container_file_t secrets`. |
| `400 Bad Request` | Host not in `DJANGO_ALLOWED_HOSTS`. On localhost: `.env` was probably copied from `.env.prod.example`; use `.env.example`. |
| Browser tests fail on `.banner` or `body[data-live=on]` | Same cause: `localhost` is not in `DJANGO_ALLOWED_HOSTS`. |
| `port is already allocated` / `address already in use` | Something else uses 8000 or 5432: set `WEB_PORT` or `DB_PORT` in `.env`. |
| `service "tunnel" has neither an image nor a build context` | A `compose.override.yaml` mentions `tunnel`, which isn't in the dev stack. Remove that part. |
| Commands on the server act on `seat-tracker-dev` | Not in the repo root, or `.env` lacks `COMPOSE_FILE` ([§ 3](#3-production-with-docker-compose)). |
| `required variable POSTGRES_HOST is missing a value` | Set it in the production `.env`: `db` for the bundled database. |
| `bind source path does not exist: …/secrets/…` | Production without secrets: run `./docker/init-secrets.sh`. |
| `password authentication failed` after changing `POSTGRES_*` | PostgreSQL keeps the values its volume was created with. Dev: `docker compose down -v` (deletes the data). |
| App uses the old bundled database after switching | Leftover `db` container and `POSTGRES_HOST=db` ([§ 3.3](#33-using-a-separate-database-container)). |
| `403 CSRF verification failed` when booking | Add `https://<your host>` to `DJANGO_CSRF_TRUSTED_ORIGINS`. Over plain HTTP in prod-mode, set `DJANGO_SECURE_COOKIES=false`. |
| Seats don't update live; `body[data-live]` is `off` | Websocket blocked: proxy not forwarding upgrades, or origin not in `ALLOWED_HOSTS`. Check the browser console and `docker compose logs web`. |
| `Waiting for DB host 'x' to resolve` | Separate DB not on a shared network: set `DB_NETWORK`/`DB_NETWORK_EXTERNAL`, or fix `POSTGRES_HOST`. |
| `database at x:5432 not accepting connections` | DB down, wrong port, or `pg_hba` rejects. Check password and user. |
| `tunnel` keeps restarting | Wrong or empty `secrets/cloudflared_token`. |
| `web` never "healthy" (Podman) | Use the provided `compose.yaml` (it defines the healthcheck). Check `DJANGO_ALLOWED_HOSTS` is set; the healthcheck uses its first entry as `Host`. |
| `unable to open database file` (container) | SQLite path not writable. Use the default `/app/data` or mount a volume there. |
| Mascot images missing in sheets | Placeholders are empty files; add the artwork ([SYSTEM_REFERENCE § Assets](./SYSTEM_REFERENCE.md#10-assets)). |
