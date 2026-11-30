# Seat Tracker

Floor-plan view of available seats, filterable by table type (4 seats, 5 seats, big table).

```sh
uv run python manage.py migrate     # creates tables + seeds the default layout
uv run python manage.py runserver   # http://localhost:8000
uv run python manage.py test core
```

- Tap a seat to book it for 10 minutes (one booking per browser session; booking another seat moves it; tap your seat again to cancel). Staff mark walk-ins via `is_occupied` in `/admin/`.
- `?seats=4|5|big` filters the plan; the header count follows the filter.
- Edit the layout in `src/core/layout.py` (seed) or via `/admin/`.
