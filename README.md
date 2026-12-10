# Seat Tracker

An interactive floor-plan web application for monitoring seat availability in real time, complete with filtering by table capacity (`4 seats`, `5 seats`, and `big table`).

## Quick Start (Local Development)

Run the following commands to configure the environment, initialize the database, and start the development server:

```sh
cp .env.example .env                # dev config
uv run python manage.py migrate     # Apply database migrations and load the default seat layout
uv run python manage.py runserver   # Launch the app at http://localhost:8000
uv run python manage.py test core   # Run the core test suite
```

Or in Docker, with PostgreSQL: `docker compose up --build`.

## Key Features & Behavior

* **Session-Based Seat Reservation:** Click any available seat to reserve it for 10 minutes (limited to one active seat per browser session). Selecting a different seat transfers the reservation, while clicking the currently reserved seat cancels it.
* **Expiration & Extension Alerts:** Users receive a prompt to extend their session by an additional 10 minutes when 2 minutes remain, followed by a `"session ended"` notification upon expiration.
* **Staff Walk-In Management:** Walk-in guests can be manually marked as occupied by staff via the `is_occupied` field in `/admin/`.
* **Dynamic Table Filtering:** Append `?seats=4|5|big` to the URL to filter the floor plan by table type; the available seat counter in the header updates automatically to match the active filter.
* **Real-Time WebSocket Updates:** Seat statuses sync live across clients via WebSockets (`/ws/seats/`) powered by Django Channels and served locally through Daphne. Note that the default in-memory channel layer supports a single process—configure `CHANNEL_LAYERS` to use `channels_redis` in `config/settings.py` when scaling across multiple workers (refer to the Docker configuration for production deployments).
* **Customizable Layout:** Modify the initial floor plan seed in `src/core/layout.py` or adjust seat configurations directly through `/admin/`.

## Documentation

Start with [docs/ONBOARDING.md](docs/ONBOARDING.md), the guide to the rest:
[architecture](docs/ARCHITECTURE.md) · [API & websocket](docs/API.md) ·
[operations](docs/OPERATIONS.md) · [testing](docs/TESTING.md) ·
[system reference](docs/SYSTEM_REFERENCE.md).

### Browser tests (Playwright)

```sh
uv run playwright install firefox                                   # once
uv run python manage.py test core.tests_browser                     # phone-size layout checks
SCREENSHOTS=shots uv run python manage.py test core.tests_browser   # + PNG per step per phone
uv run python manage.py test core --exclude-tag=browser             # skip them for a quick run
```

## Configuration

All settings come from environment variables, loaded from `.env` if present
(templates: `.env.example` for dev, `.env.prod.example` for production). Any `NAME` may be given as `NAME_FILE=/path` instead, which
is how docker secrets are passed. No `POSTGRES_HOST` means SQLite.

## Docker (development)

`compose.yaml` runs the app (`runserver`, reloads on edits) and PostgreSQL 18. No
`.env` or secrets needed.

```sh
docker compose up --build          # http://localhost:8000
```

Ports are configurable in `.env`: `WEB_PORT`, `WEB_BIND`, `DB_PORT` (set it if
5432 is taken). See [docs/OPERATIONS.md](docs/OPERATIONS.md#2-development-with-docker-compose).

## Docker (production)

`compose.prod.yaml`, on top of `compose.yaml`, runs the app (Daphne), PostgreSQL 18
and a Cloudflare tunnel. No ports are published; traffic only comes in through the
tunnel. Needs Compose v2.24.4+. Run these from the repo root: in a subdirectory
`docker compose` misses the `.env` and uses the dev stack.

```sh
cp .env.prod.example .env          # set DJANGO_ALLOWED_HOSTS / CSRF origins
./docker/init-secrets.sh           # secrets/{django_secret_key,postgres_password,cloudflared_token}
docker compose up -d --build
docker compose exec web python manage.py createsuperuser
```

In Cloudflare Zero Trust, give the tunnel a public hostname pointing at
`http://web:8000` (websockets work through tunnels without extra settings).

* **Secrets** are docker file secrets in `secrets/` (gitignored, kept out of the
  image). The folder is `700` and the files `644`, because containers run as their
  own users. On SELinux hosts the script also labels them `container_file_t`.
* **Startup:** `wait_for_db` waits until the DB host resolves and accepts
  connections (`DB_WAIT_TIMEOUT`), then migrations run. Use `SKIP_MIGRATE=1` for
  one-off commands.
* **Separate DB container:** set `COMPOSE_PROFILES=` (empty, so the bundled db
  doesn't start) **and** `POSTGRES_HOST=<its name on its network>`, plus
  `DB_NETWORK=<that network>` and `DB_NETWORK_EXTERNAL=true`. If the bundled db
  has run before, [remove it first](docs/OPERATIONS.md#33-using-a-separate-database-container).
* **Scaling:** a single Daphne process with the in-memory channel layer. More
  processes need Redis (`channels-redis`) for websocket fan-out.
* **Podman:** works via `podman.socket` + `DOCKER_HOST`. The healthcheck lives in
  compose too, because OCI-format images drop the Dockerfile `HEALTHCHECK`.
