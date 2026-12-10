# System Reference

A complete description of Seat Tracker's behaviour, data, screens, interfaces
and deployment, enough to understand or re-implement the system without reading
the code. Companion docs: [ONBOARDING](./ONBOARDING.md) (orientation),
[ARCHITECTURE](./ARCHITECTURE.md) (structure and rationale), [API](./API.md)
(wire formats), [OPERATIONS](./OPERATIONS.md) (running it), [TESTING](./TESTING.md)
(verification).

## Contents

1. [Purpose and scope](#1-purpose-and-scope)
2. [Glossary](#2-glossary)
3. [Data model](#3-data-model)
4. [Floor layout](#4-floor-layout)
5. [Seat state](#5-seat-state)
6. [Booking rules](#6-booking-rules)
7. [Availability count and filter](#7-availability-count-and-filter)
8. [Screens: banner and sheets](#8-screens-banner-and-sheets)
9. [Navigation and URL state](#9-navigation-and-url-state)
10. [Assets](#10-assets)
11. [Realtime behaviour](#11-realtime-behaviour)
12. [Administration](#12-administration)
13. [Configuration, deployment and security](#13-configuration-deployment-and-security)
14. [Limitations and known gaps](#14-limitations-and-known-gaps)
15. [Constants](#15-constants)
16. [Technology stack](#16-technology-stack)

---

## 1. Purpose and scope

Seat Tracker shows a single room's seats on a phone-sized floor plan and lets
anonymous visitors hold one seat for a short time. It answers "is there room,
and where?" in real time and prevents two visitors from claiming the same
seat. It does not handle payments, accounts, reservations in advance, or
multiple rooms.

## 2. Glossary

| Term | Definition |
|------|------------|
| Seat | A bookable place. Has a public number (1–57), a grid position, and belongs to one table. |
| Table | A named group of seats with a **kind** used for filtering. |
| Kind | `4` ("4 Seats"), `5` ("5 Seats"), `big` ("Big Table"). |
| Occupied | Staff-set flag. The seat is taken independent of bookings (e.g. walk-in). |
| Booking | Hold on a seat by one session until `booked_until`. Stored on the seat itself. |
| Live booking | A booking with `booked_until` later than now. Others are expired and ignored. |
| Session / me | The visitor's Django session. Its key identifies the booker. |
| Viewer state | `free`, `taken` or `mine`: a seat as seen by one session. |
| Filter / option | The selected kind (`?seats=`). Empty means all kinds. |
| Sheet | The bottom dialog. Exactly zero or one is open. |
| Banner | The blue bar at the top: seat count or booking timer. |

## 3. Data model

**Table**

| Field | Type | Notes |
|-------|------|-------|
| `id` | int PK | |
| `name` | text ≤ 50 | e.g. "Row 5", "Big Table" |
| `kind` | `4` \| `5` \| `big` | Display labels: "4 Seats", "5 Seats", "Big Table" |

**Seat**

| Field | Type | Notes |
|-------|------|-------|
| `id` | int PK | Used in URLs and the websocket (`pk`). Not shown to users. |
| `table` | FK → Table | Cascade delete |
| `number` | positive int, unique | Shown as "Seat N" |
| `row`, `col` | positive int | 1-based grid position. `(row, col)` unique. |
| `is_occupied` | bool, default false | Staff flag |
| `booked_by` | text ≤ 40, may be empty | Booker's session key |
| `booked_until` | datetime, nullable | Booking expiry (UTC) |

Default ordering is `(row, col)`. Derived values:
`is_booked(now) = booked_until is not null and booked_until > now`, and
`state_for(session, now)` (see [§ 5](#5-seat-state)).

Migrations: `0001` creates both tables; `0002` seeds the layout ([§ 4](#4-floor-layout));
`0003` adds `number` (backfilled 1.. in `(row, col)` order) and the two booking fields.

## 4. Floor layout

The page draws a **6-column grid**. Columns 1–2 of rows 1–6 hold a grey block
(a counter or service area), so seat rows widen further down. A striped divider
separates the main floor from the **big table** zone below it.

| Table | Kind | Grid row | Columns | Seats | Numbers |
|-------|------|----------|---------|-------|---------|
| Row 1 | 5 | 1 | 4–6 | 3 | 1–3 |
| Row 2 | 5 | 2 | 3–6 | 4 | 4–7 |
| Row 3 | 4 | 3 | 3–6 | 4 | 8–11 |
| Row 4 | 4 | 4 | 3–6 | 4 | 12–15 |
| Row 5 | 4 | 5 | 3–6 | 4 | 16–19 |
| Row 6 | 4 | 6 | 3–6 | 4 | 20–23 |
| Row 7 | 4 | 7 | 2–6 | 5 | 24–28 |
| Row 8 | 4 | 8 | 2–6 | 5 | 29–33 |
| Row 9 | 4 | 9 | 2–6 | 5 | 34–38 |
| Row 10 | 4 | 10 | 2–6 | 5 | 39–43 |
| Row 11 | 4 | 11 | 2–6 | 5 | 44–48 |
| Row 12 | 5 | 12 | 2–6 | 5 | 49–53 |
| Big Table | big | 14–15 | 1–2 | 4 | 54–57 |

Totals: **57 seats**: kind `4` = 41, kind `5` = 12, `big` = 4. Big-table seats
are drawn horizontally in a 2×2 block below the divider; their stored rows and
columns only set the numbering order. The layout is defined in
`src/core/layout.py` and can be edited afterwards in the admin.

## 5. Seat state

For a viewer with session key `me` at time `now`:

```
if booked_until > now and booked_by == me (and me exists):  mine
elif is_occupied or booked_until > now:                      taken
else:                                                        free
```

**Visuals**

| State | Look |
|-------|------|
| free | Solid blue seat (`#2c55b4`) with armrests |
| taken | Hollow seat: dashed grey outline, grey armrests |
| mine | Solid red seat (`#e8332f`) with the `seat-mine.png` face |
| outside filter | Pale grey (`#c8c6d8`), no shadow (applies on top of the state) |
| selected | Dashed blue box with a light-blue tint around the seat and armrests |
| selected and mine | Additionally a small "your seat" tag above |

## 6. Booking rules

| # | Rule |
|---|------|
| R1 | A booking lasts **10 minutes** from the moment it is made or extended. |
| R2 | A session holds **at most one** booking. Booking a second seat releases the first in the same transaction. |
| R3 | A seat can be booked if it is **not occupied** and has **no live booking by another session**. Rebooking your own seat restarts it at 10 minutes. |
| R4 | Booking is **atomic**: of two simultaneous attempts, exactly one wins; the other sees "Taken". |
| R5 | Only the booker can **cancel** or **extend**, and only while the booking is live. |
| R6 | Extending sets the end to **now + 10 minutes** (not old end + 10). Unlimited extensions. |
| R7 | When **≤ 2 minutes** remain, the visitor is asked to extend (once per booking end time). Answering "No" suppresses the prompt for that booking; the booking continues. |
| R8 | **Expiry is passive:** at `booked_until` the seat simply counts as free. No job runs. |
| R9 | After expiry, the booker is shown **"Your booking session has ended"** once, on their next page load (automatic when the page is open). Then the stale booking data is cleared. |
| R10 | Staff marking a seat **occupied** makes it taken for everyone else, and blocks new bookings on it. A live booking already on it is not cancelled: the booker still sees it as theirs (and can extend or cancel) until it ends. Clear the booking in the admin to evict them. |
| R11 | A session is created only on the first booking. Viewing needs no cookie. |

## 7. Availability count and filter

- **Count** (banner, when you have no booking) = seats that match the filter
  and are **free** for you. Your own booked seat is **not** counted as available.
- **Filter** (`Seat Options` menu): 4 Seats / 5 Seats / Big Table, plus
  "Show all" when one is active. Non-matching seats are dimmed but still tappable.
- The count updates live ([§ 11](#11-realtime-behaviour)).

## 8. Screens: banner and sheets

The page always shows: the **banner**, the **floor plan**, a **zoom** button
(bottom right, toggles a 1.35× zoom of the floor), and a blue **tab bar** at the
bottom (decorative).

### Banner

| Mode | When | Content |
|------|------|---------|
| Availability | No live booking | `<count>` · "Seats Available" · **Seat Options ⌄** dropdown |
| Booking | You have a live booking | `MM:SS` countdown · "Seat N / Time Left" · red **Cancel Booking** button |

The countdown ticks every second from the server's remaining time, so a wrong
device clock doesn't matter, and turns a soft red at ≤ 2:00. **Cancel Booking**
opens the cancel sheet; it does not cancel immediately. In booking mode the
filter menu is hidden.

### Sheets

At most one opens, sliding up over a dimmed page. Tapping the dimmed area or
the handle closes it, except **expiring**, which must be answered.

| Sheet | Shown when | Content | Actions |
|-------|-----------|---------|---------|
| **offer** | You select a free seat | "Seat N / Available", "want to book?" (+ "This replaces your booking for Seat M." if you hold one) | **Yes** (book) · **No** |
| **booked** | Right after booking | `booking-confirmed.png`, "Your seat has been booked!", "you have 10 minutes until your booking ends" | close |
| **taken** | You select a seat that is occupied or held by someone else, or your booking attempt lost | "Seat N / Taken", "pick another seat" | **Close** |
| **cancel** | You select your own seat (or press Cancel Booking) | "Seat N / Booked", "want to cancel booking?" | **Yes** (red, cancels) · **No** |
| **canceled** | Right after cancelling | `booking-canceled.png`, "Your booking has been canceled", "bye-bye!" | close |
| **expiring** | ≤ 2 min left, not declined, no other sheet open | `booking-expiring.png`, "your booking ends in N minutes", "want to extend?" | **Yes** (extend) · **No** (decline) |
| **extended** | Right after extending | `booking-confirmed.png`, "Your booking has been extended!", "you have 10 minutes until your booking ends" | close |
| **ended** | Your booking expired and you haven't been told, no other sheet open | `booking-canceled.png`, "Your booking session has ended", "bye-bye!" | close |

Precedence when several could apply: a sheet for the selected seat comes first,
then **expiring**, then **ended**.

### Typical journey

```
floor ──tap free seat──▶ offer ──Yes──▶ booked ──close──▶ floor (timer banner, red seat)
                           └─No──▶ floor
floor (booked) ──tap own seat / Cancel Booking──▶ cancel ──Yes──▶ canceled ──▶ floor
… 8 min later (page reloads itself) ──▶ expiring ──Yes──▶ extended
                                             └─No──▶ floor … at expiry ──▶ ended
```

## 9. Navigation and URL state

All screens are `GET /` with query parameters. Full parameter and endpoint
specification: [API § GET /](./API.md#get-).

- `seats` = filter; `seat` = selected seat id; `booked` / `canceled` /
  `extended` = one-shot flags set by redirects after actions.
- Links on the page drop the one-shot flags, so a flag never reappears on the
  next tap.
- Actions are POST forms (CSRF-protected) that redirect back, keeping the filter.
- **Automatic navigation:** while you hold a booking, the page reloads itself at
  2 minutes before the end (so the prompt appears), or at the end if you
  declined (so "ended" appears). It also reloads when the websocket reports a
  change to your own seat (from another tab, or expiry), or to the seat whose
  sheet is open.

## 10. Assets

Mascot images in `src/core/static/core/assets/`. They are **empty placeholder
files** until artwork is added. Keep the names, or change the references in
the templates.

| File | Shown | Size on screen |
|------|-------|----------------|
| `seat-mine.png` | On your red seat | 16×16 px (10×10 at the big table) |
| `booking-confirmed.png` | booked, extended sheets | 140×140 px |
| `booking-canceled.png` | canceled, ended sheets | 140×140 px |
| `booking-expiring.png` | expiring sheet | 140×140 px |

All are scaled to fit their box (`object-fit: contain`). Font: Inter
(Google Fonts) with a system fallback. Palette (CSS variables in `style.css`):
blue `#2c55b4`, soft blue `#a9b8e3`, dim `#c8c6d8`, block `#d6d8e8`, paper
`#f4f4f6`, grid `#e3e3e8`, red `#e8332f`. The page is at most 420 px wide on a
10 px grid background.

## 11. Realtime behaviour

- Every open page holds a websocket to `/ws/seats/` and receives a full
  snapshot of seat states, personalised per viewer: on connect, after every
  committed change (book, cancel, extend, any admin edit of a seat), and at the
  moment the next booking expires.
- The page updates seats, their accessible labels and the count **in place**.
  It reloads instead when your own seat's state changed, or the seat in the open
  sheet changed (e.g. someone booked the seat you were about to book; you then
  see "Taken").
- If the connection drops, the page reconnects with backoff (1 s → 30 s) and
  catches up from the on-connect snapshot.
- Fan-out is per server process (in-memory channel layer).

Message format: [API § WebSocket](./API.md#websocket-wsseats).

## 12. Administration

- `/admin/` (Django admin, staff accounts via `createsuperuser`).
- **Tables:** edit name and kind, with the table's seats inline.
- **Seats:** list with number, table, occupied, booked-until. Toggle
  **occupied** directly in the list; filter by occupied or kind. Changes are
  pushed live to all viewers.
- Adding seats: create them with a unique number and an unused `(row, col)`. The
  page renders main-floor seats by grid position and big-table seats in the
  bottom block.

## 13. Configuration, deployment and security

- **Configuration:** environment variables, optionally from `.env`; any value
  can come from a file via `NAME_FILE`. Full list:
  [OPERATIONS § Configuration reference](./OPERATIONS.md#configuration-reference).
- **Database:** PostgreSQL when `POSTGRES_HOST` is set, else SQLite.
- **Development:** on the host with SQLite, or `compose.yaml`: `web` (`runserver`,
  reloads on edits) and `db` (PostgreSQL 18), on localhost with configurable
  ports. Details: [OPERATIONS § 2](./OPERATIONS.md#2-development-with-docker-compose).
- **Production:** Docker Compose (`compose.yaml` + `compose.prod.yaml`) with `web` (Daphne, non-root, healthcheck),
  `db` (PostgreSQL 18, optional), and `tunnel` (cloudflared). No host ports.
  Secrets are Docker file secrets. Startup waits for the DB (DNS + connect),
  then migrates. Details: [OPERATIONS § 3](./OPERATIONS.md#3-production-with-docker-compose).
- **Security properties:**
  - Production refuses to start without a secret key; debug is off by default.
  - Host header and websocket origin are restricted to `DJANGO_ALLOWED_HOSTS`.
  - All state-changing requests are POST with CSRF tokens; trusted HTTPS
    origins come from `DJANGO_CSRF_TRUSTED_ORIGINS`.
  - Session and CSRF cookies are HTTPS-only outside debug; `X-Forwarded-Proto`
    is trusted only when `DJANGO_BEHIND_PROXY` is set.
  - Booking ownership is enforced server-side (session key match) for cancel
    and extend.
  - The tunnel container cannot reach the database network. Secrets never enter
    the image or the git repo.

## 14. Limitations and known gaps

- No user accounts: a booking is tied to one browser's cookie. Another browser
  or device is another person, and clearing cookies abandons the booking (it
  expires normally).
- No booking history, analytics, or advance reservations.
- Single room; layout changes are code (`layout.py`) or admin edits.
- One server process unless Redis is added for the channel layer.
- Mascot images are placeholders ([§ 10](#10-assets)).
- The "Seat Options" filter is unavailable while you hold a booking.
- `pyproject.toml` declares a `seat-tracker` console script pointing to a
  module that does not exist (unused; harmless with uv's virtual project).

## 15. Constants

| Constant | Value | Location |
|----------|-------|----------|
| `BOOKING_LENGTH` | 10 minutes | `src/core/views.py` |
| `EXTEND_PROMPT_AT` | 2 minutes | `src/core/views.py` |
| `EXTEND_DECLINED` | session key `extend_declined_for` | `src/core/views.py` |
| Websocket group | `seats` | `src/core/realtime.py` |
| Expiry push delay | `booked_until` + 0.25 s | `src/core/consumers.py` |
| Page self-reload slack | + 0.5 s | `src/core/views.py` (`reload_in_ms`) |
| Reconnect backoff | 1 s doubling to 30 s | `floor_plan.html` |
| Timer turns red | ≤ 120 s | `floor_plan.html` |
| `DB_WAIT_TIMEOUT` | 60 s (env) | `config/settings.py` |
| App container user | `app`, uid 10001 | `Dockerfile` |
| Healthcheck | `GET /healthz` every 30 s | `Dockerfile`, `compose.yaml` |

## 16. Technology stack

| Layer | Technology |
|-------|------------|
| Language | Python 3.14 |
| Web framework | Django 6.1 (templates, ORM, admin, sessions, CSRF) |
| Realtime | Django Channels 4.3, in-memory channel layer |
| Server | Daphne 4.2 (ASGI; also powers `runserver`) |
| Static files | WhiteNoise 6 (compressed) |
| Database | PostgreSQL 18 via psycopg 3 (prod, dev Compose), SQLite (dev on the host, tests) |
| Config | python-dotenv + environment variables + `*_FILE` secrets |
| Frontend | Server-rendered HTML, one CSS file, small inline vanilla JS |
| Packaging | uv (`pyproject.toml`, `uv.lock`) |
| Containers | Docker / Podman, Compose v2.24.4+, cloudflared 2026.11.2 |
| Tests | Django test runner, Channels `WebsocketCommunicator`, Playwright (Firefox) |
