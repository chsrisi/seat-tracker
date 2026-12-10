# Onboarding

Start here. This page explains what Seat Tracker is, how it fits together at a
level below the [README](../README.md), and where to read next.

## The docs

| Doc | Read it when you want to… |
|-----|---------------------------|
| [ONBOARDING.md](./ONBOARDING.md) | get oriented (this page) |
| [ARCHITECTURE.md](./ARCHITECTURE.md) | understand how the parts connect, and where code lives (annotated tree) |
| [API.md](./API.md) | call or change an HTTP endpoint or the websocket |
| [OPERATIONS.md](./OPERATIONS.md) | run it: local dev, Docker, production, every `.env` option, troubleshooting |
| [TESTING.md](./TESTING.md) | run the tests, or know what a given test protects |
| [SYSTEM_REFERENCE.md](./SYSTEM_REFERENCE.md) | look up any rule, number, screen or setting without reading code |

Suggested path for a new contributor: this page → [ARCHITECTURE](./ARCHITECTURE.md)
→ [OPERATIONS § Local development](./OPERATIONS.md#1-local-development-no-docker)
→ [TESTING](./TESTING.md). Use [SYSTEM_REFERENCE](./SYSTEM_REFERENCE.md) as the dictionary.

## What this is

Seat Tracker is a mobile-first web page showing a room's floor plan (a study
space or café: rows of single seats plus one "big table"), with live seat
availability. A visitor can:

1. **see** how many seats are free, optionally filtered by table type
   (*4 Seats*, *5 Seats*, *Big Table*);
2. **book** one seat for **10 minutes**: tap it and confirm;
3. **extend** the booking when it is about to run out (prompted at 2 minutes left);
4. **cancel** it, from the seat or from the countdown bar at the top;
5. be told when the booking **has ended**.

Every open browser sees seats change within a moment: bookings, cancellations,
expiries and staff edits are pushed over a websocket.

There are **no user accounts**. A booking belongs to the visitor's browser
session (a cookie). Staff use the Django admin (`/admin/`), for example to mark
a walk-in's seat as occupied.

## The shape of it in one minute

- **One Django 6 project** (`config/`) with **one app** (`src/core/`).
- **Server-rendered HTML.** The whole UI is one page (`/`). Its state lives in
  the URL query string (`?seat=12&booked=1&seats=4`), so every screen is a
  plain GET. The only JavaScript is the countdown, a websocket client and two
  timers. Actions (book, cancel, extend) are form POSTs that redirect back.
- **Two models:** `Table` (a group of seats with a *kind*: 4/5/big) and `Seat`
  (grid position, number, staff "occupied" flag, and the current booking:
  `booked_by` = session key, `booked_until` = expiry time).
- **Expiry is lazy.** Nothing runs when a booking expires; a booking whose
  `booked_until` is in the past simply counts as free.
- **Realtime:** Django Channels, served by Daphne. Writes call
  `notify_seats_changed()`; each connected socket then sends its viewer a fresh,
  personalised snapshot (`free` / `taken` / `mine`).
- **Production:** Docker Compose with the app, PostgreSQL 18 and a Cloudflare
  tunnel. No ports are exposed on the host. Secrets are Docker file secrets.

More detail on every point: [ARCHITECTURE.md](./ARCHITECTURE.md).

## Vocabulary

| Term | Meaning |
|------|---------|
| **Seat** | One bookable place, shown as a chair icon. Has a public **number** (1–57). |
| **Table / kind** | Grouping used by the *Seat Options* filter: `4`, `5`, `big`. |
| **Option / filter** | The `?seats=` query param; dims seats of other kinds and changes the count. |
| **Occupied** | Staff-set flag (`is_occupied`); the seat is taken regardless of bookings. |
| **Booking** | `booked_by` + `booked_until` on a seat; valid while `booked_until > now`. |
| **Mine / taken / free** | A seat's state *as seen by one viewer*. |
| **Sheet** | The bottom dialog (offer, booked, cancel, …). Which one shows is decided server-side. |
| **Session** | Django session; its key identifies "you". Created on the first booking. |

Full glossary and every rule: [SYSTEM_REFERENCE.md](./SYSTEM_REFERENCE.md).

## Your first hour

```sh
cp .env.example .env                   # dev settings, work unchanged
uv run python manage.py migrate        # creates and seeds the 57-seat layout
uv run python manage.py runserver      # http://localhost:8000
```

(Or with Docker and PostgreSQL: `docker compose up --build`.)

Open it in two browsers (or a normal and a private window), book a seat in one,
and watch the other update. Then:

- run the tests: `uv run python manage.py test core` ([TESTING.md](./TESTING.md));
- read `src/core/views.py`: the whole booking flow is ~170 lines;
- create an admin user (`uv run python manage.py createsuperuser`), mark a seat
  occupied at `/admin/`, and watch the page update.

## Where things are decided

| Question | File |
|----------|------|
| Which seats exist and where | `src/core/layout.py` (seeded by migrations) |
| Booking rules, durations, which sheet shows | `src/core/views.py` |
| A seat's state for a viewer | `Seat.state_for()` in `src/core/models.py` |
| What is pushed live, and when | `src/core/consumers.py`, `src/core/realtime.py`, `src/core/signals.py` |
| Look and feel | `src/core/static/core/style.css`, `src/core/templates/core/` |
| Configuration | `config/settings.py`; options in [OPERATIONS.md § Configuration](./OPERATIONS.md#configuration-reference) |
| Running in Docker | `Dockerfile`, `compose.yaml` (dev), `compose.prod.yaml` (production), `docker/` |

## Known gaps

Worth knowing before you build on it (also in [SYSTEM_REFERENCE § Limitations](./SYSTEM_REFERENCE.md#14-limitations-and-known-gaps)):
no user accounts; one booking per browser, not per person; the four mascot
images in `static/core/assets/` are empty placeholders awaiting artwork; a single
server process (the websocket layer needs Redis to scale out).
