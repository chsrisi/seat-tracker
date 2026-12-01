# Operations

How to run Seat Tracker in every mode, every configuration option, and how to
fix common problems. Background on the moving parts: [ARCHITECTURE](./ARCHITECTURE.md).
Running the test suites: [TESTING](./TESTING.md).

| Mode | Database | Server | Section |
|------|----------|--------|---------|
| Dev, local | SQLite | `runserver` (Daphne) | [1](#1-local-development-no-docker) |
| Dev, Docker | SQLite in the container | Daphne | [2](#2-development-in-docker-single-container) |
| Prod, Docker Compose | PostgreSQL 18 (bundled or separate) | Daphne + Cloudflare tunnel | [3](#3-production-with-docker-compose) |
| Prod, local (no Docker) | PostgreSQL | Daphne behind your proxy | [4](#4-production-without-docker) |

**Requirements:** Python 3.14 and [uv](https://docs.astral.sh/uv/) for local
modes. Docker with Compose v2.20+ (or Podman, see [§ Podman](#podman)) for
container modes.

---

## 1. Local development (no Docker)

```sh
cp .env.example .env
echo DJANGO_DEBUG=true >> .env          # or edit DJANGO_DEBUG=true in place
uv sync                                 # installs deps incl. dev (Playwright)
uv run python manage.py migrate         # creates db.sqlite3 and seeds 57 seats
uv run python manage.py createsuperuser # optional, for /admin/
uv run python manage.py runserver       # http://localhost:8000 (HTTP + websockets)
```

- With `DJANGO_DEBUG=true`, a development secret key is used and
  `ALLOWED_HOSTS` defaults to `localhost,127.0.0.1`. If you copied
  `.env.example`, also remove or adjust `DJANGO_ALLOWED_HOSTS=seats.example.com`,
  otherwise localhost gets `400 Bad Request`.
- Leave `POSTGRES_HOST` unset to use SQLite (`db.sqlite3`, or `SQLITE_PATH`).
- Testing on a phone on your LAN: `runserver 0.0.0.0:8000` and add your
  machine's IP to `DJANGO_ALLOWED_HOSTS`.
- Reset the data: delete `db.sqlite3` and run `migrate` again.

## 2. Development in Docker (single container)

Runs the production image with SQLite, without Compose:

```sh
docker build -t seat-tracker .
docker run --rm -p 8000:8000 \
  -e DJANGO_DEBUG=true -e DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1 \
  -v seat-tracker-data:/app/data \
  seat-tracker
```

- SQLite lives at `/app/data/db.sqlite3` (`SQLITE_PATH` is preset in the image);
  the volume keeps it between runs.
- The entrypoint migrates on start, so the seats are seeded automatically.
- `DJANGO_DEBUG=true` avoids needing a secret key and HTTPS-only cookies.
  Don't expose this publicly.

## 3. Production with Docker Compose

`compose.yaml` runs three services: `web` (the app), `db` (PostgreSQL 18) and
`tunnel` (cloudflared). No ports are published; traffic arrives only through
the Cloudflare tunnel.

### 3.1 First deployment

1. **Create a tunnel** in Cloudflare Zero Trust → *Networks → Tunnels* →
   *Create tunnel* (type *Cloudflared*). Copy its **token**.
2. **Add a public hostname** to the tunnel, e.g. `seats.example.com`, with
   service **`http://web:8000`**. Websockets work through tunnels without extra
   settings.
3. **Configure:**
   ```sh
   cp .env.example .env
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
bundled one. Join that container's Docker network instead, so its name resolves:

```ini
# .env
COMPOSE_PROFILES=                 # empty: bundled "db" service is not started
DB_NETWORK=otherstack_default     # see `docker network ls`
DB_NETWORK_EXTERNAL=true
POSTGRES_HOST=postgres            # that container's name/alias on DB_NETWORK
POSTGRES_DB=seat_tracker
POSTGRES_USER=seat_tracker
```

Put that server's password in `secrets/postgres_password`, and make sure the
database and user exist. At startup, `wait_for_db` first waits for
`POSTGRES_HOST` to **resolve**, then for it to **accept connections**, logging
which one it's stuck on. It gives up after `DB_WAIT_TIMEOUT` seconds (default
60) and the container restarts.

A database on the host or another machine: set `POSTGRES_HOST` to its address
and leave `DB_NETWORK*` unset (the stack creates its own `db` network).

### 3.4 Day-2 tasks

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

Works through Podman's Docker-compatible socket:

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
| `POSTGRES_HOST` | unset → SQLite (Compose: `db`) | Set → PostgreSQL at this host. |
| `POSTGRES_PORT` | `5432` | |
| `POSTGRES_DB` | `seat_tracker` | Also used by the bundled `db` container. |
| `POSTGRES_USER` | `seat_tracker` | Also used by the bundled `db` container. |
| `POSTGRES_PASSWORD` | empty | Use `POSTGRES_PASSWORD_FILE` (Compose does). |
| `SQLITE_PATH` | `./db.sqlite3` (image: `/app/data/db.sqlite3`) | SQLite file when `POSTGRES_HOST` is unset. |
| `DB_WAIT_TIMEOUT` | `60` | Seconds `wait_for_db` waits for DNS + connection at startup. |

### Container and Compose

| Variable | Default | Where | Description |
|----------|---------|-------|-------------|
| `SKIP_MIGRATE` | `0` | entrypoint | `1` = don't run `migrate` on start. |
| `COMPOSE_PROFILES` | `bundled-db` (in `.env.example`) | Compose | Include the `db` service. Empty = external DB. |
| `DB_NETWORK` | `seat-tracker_db` | Compose | Name of the app↔DB network. |
| `DB_NETWORK_EXTERNAL` | `false` | Compose | `true` = join an existing network (separate DB container). |

Compose always sets these for `web`, overriding `.env`:
`DJANGO_SECRET_KEY_FILE`, `POSTGRES_PASSWORD_FILE`, `DJANGO_BEHIND_PROXY=true`,
and `POSTGRES_HOST=${POSTGRES_HOST:-db}`.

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
| `400 Bad Request` | Host not in `DJANGO_ALLOWED_HOSTS`. |
| `403 CSRF verification failed` when booking | Add `https://<your host>` to `DJANGO_CSRF_TRUSTED_ORIGINS`. Over plain HTTP in prod-mode, set `DJANGO_SECURE_COOKIES=false`. |
| Seats don't update live; `body[data-live]` is `off` | Websocket blocked: proxy not forwarding upgrades, or origin not in `ALLOWED_HOSTS`. Check the browser console and `docker compose logs web`. |
| `Waiting for DB host 'x' to resolve` | Separate DB not on a shared network: set `DB_NETWORK`/`DB_NETWORK_EXTERNAL`, or fix `POSTGRES_HOST`. |
| `database at x:5432 not accepting connections` | DB down, wrong port, or `pg_hba` rejects. Check password and user. |
| `tunnel` keeps restarting | Wrong or empty `secrets/cloudflared_token`. |
| `web` never "healthy" (Podman) | Use the provided `compose.yaml` (it defines the healthcheck). Check `DJANGO_ALLOWED_HOSTS` is set; the healthcheck uses its first entry as `Host`. |
| `unable to open database file` (container) | SQLite path not writable. Use the default `/app/data` or mount a volume there. |
| Mascot images missing in sheets | Placeholders are empty files; add the artwork ([SYSTEM_REFERENCE § Assets](./SYSTEM_REFERENCE.md#10-assets)). |
