# Seat Tracker

Floor-plan view of available seats, filterable by table type (4 seats, 5 seats, big table).

```sh
uv run python manage.py migrate     # creates tables + seeds the default layout
uv run python manage.py runserver   # http://localhost:8000
uv run python manage.py test core
```

- Tap a seat to book it for 10 minutes (one booking per browser session; booking another seat moves it; tap your seat again to cancel). With 2 minutes left you're asked to extend by another 10.  When it runs out you get a "session ended" notice. Staff mark walk-ins via `is_occupied` in `/admin/`.
- `?seats=4|5|big` filters the plan; the header count follows the filter.
- Seats update live over a websocket (`/ws/seats/`, Django Channels). `runserver`
  serves it via Daphne. In-memory channel layer = one process only; for several
  workers set `CHANNEL_LAYERS` to `channels_redis` (see `config/settings.py`).
  Production: `uv run daphne config.asgi:application` (or uvicorn).
- Edit the layout in `src/core/layout.py` (seed) or via `/admin/`.

### Browser tests (Playwright)

```sh
uv run playwright install firefox                                   # once
uv run python manage.py test core.tests_browser                     # phone-size layout checks
SCREENSHOTS=shots uv run python manage.py test core.tests_browser   # + PNG per step per phone
uv run python manage.py test core --exclude-tag=browser             # skip them for a quick run
```
