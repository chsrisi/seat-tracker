# Seat Tracker

Floor-plan view of available seats, filterable by table type (4 seats, 5 seats, big table).

```sh
cp .env.example .env && echo DJANGO_DEBUG=true >> .env   # local dev config
uv run python manage.py migrate     # creates tables + seeds the default layout
uv run python manage.py runserver   # http://localhost:8000
uv run python manage.py test core
```

- Tap a seat to book it for 10 minutes (one booking per browser session; booking another seat moves it; tap your seat again to cancel). With 2 minutes left you're asked to extend by another 10.  When it runs out you get a "session ended" notice. Staff mark walk-ins via `is_occupied` in `/admin/`.
- `?seats=4|5|big` filters the plan; the header count follows the filter.
- Seats update live over a websocket (`/ws/seats/`, Django Channels). `runserver`
  serves it via Daphne. In-memory channel layer = one process only; for several
  workers set `CHANNEL_LAYERS` to `channels_redis` (see `config/settings.py`).
  Production: see Docker below.
- Edit the layout in `src/core/layout.py` (seed) or via `/admin/`.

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
(see `.env.example`). Any `NAME` may be given as `NAME_FILE=/path` instead, which
is how docker secrets are passed. No `POSTGRES_HOST` means SQLite.

## Docker (production)

`compose.yaml` runs the app (Daphne), PostgreSQL 18 and a Cloudflare tunnel. No
ports are published; traffic only comes in through the tunnel.

```sh
cp .env.example .env               # set DJANGO_ALLOWED_HOSTS / CSRF origins
./docker/init-secrets.sh           # secrets/{django_secret_key,postgres_password,cloudflared_token}
docker compose up -d --build
docker compose exec web python manage.py createsuperuser
```

In Cloudflare Zero Trust, give the tunnel a public hostname pointing at
`http://web:8000` (websockets work through tunnels without extra settings).

- **Secrets** are docker file secrets in `secrets/` (gitignored, kept out of the
  image). The folder is `700` and the files `644`, because containers run as their
  own users. On SELinux hosts the script also labels them `container_file_t`.
- **Startup:** `wait_for_db` waits until the DB host resolves and accepts
  connections (`DB_WAIT_TIMEOUT`), then migrations run. Use `SKIP_MIGRATE=1` for
  one-off commands.
- **Separate DB container:** set `COMPOSE_PROFILES=` (empty, so the bundled db
  doesn't start), `DB_NETWORK=<its network>`, `DB_NETWORK_EXTERNAL=true` and
  `POSTGRES_HOST=<its name on that network>`. See `.env.example`.
- **Scaling:** a single Daphne process with the in-memory channel layer. More
  processes need Redis (`channels-redis`) for websocket fan-out.
- **Podman:** works via `podman.socket` + `DOCKER_HOST`. The healthcheck lives in
  compose too, because OCI-format images drop the Dockerfile `HEALTHCHECK`.
