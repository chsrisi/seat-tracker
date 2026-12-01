# API

Every HTTP endpoint and the websocket. The app is server-rendered, so most
endpoints return HTML or redirects rather than JSON. The UI states these
produce are described in [SYSTEM_REFERENCE § Screens](./SYSTEM_REFERENCE.md#8-screens-banner-and-sheets);
how the pieces fit is in [ARCHITECTURE](./ARCHITECTURE.md).

**Conventions**

- **Identity** is the Django session cookie (`sessionid`). It is created on
  the first successful `book` call. Requests without it are anonymous viewers.
- **CSRF:** all POSTs need Django's CSRF token (`csrfmiddlewaretoken` form
  field plus the `csrftoken` cookie). Over HTTPS the origin must be listed in
  `DJANGO_CSRF_TRUSTED_ORIGINS` ([OPERATIONS](./OPERATIONS.md#configuration-reference)).
- **Host:** requests with a `Host` not in `DJANGO_ALLOWED_HOSTS` get `400`.
- `<pk>` is a seat's database id (what the HTML's `data-id` holds), **not** its
  public number.
- **Redirect targets** always start with `seat`, then any flag, then `seats`,
  e.g. `/?seat=12&booked=1&seats=4`.

## Summary

| Method | Path | Purpose | Response |
|--------|------|---------|----------|
| GET | `/` | The floor plan page (all UI) | 200 HTML |
| GET | `/healthz` | Liveness probe | 200 `ok` |
| POST | `/seats/<pk>/book/` | Book a seat for 10 min | 302 → `/` |
| POST | `/seats/<pk>/cancel/` | Cancel your booking | 302 → `/` |
| POST | `/seats/<pk>/extend/` | Extend, or decline the prompt | 302 → `/` |
| WS | `/ws/seats/` | Live seat states (server push) | JSON messages |
| * | `/admin/` | Django admin (staff) | HTML |
| GET | `/static/…` | CSS and images (WhiteNoise in prod) | files |

---

## GET `/`

The only page. Renders the banner, floor plan and at most one sheet.

**Query parameters**

| Param | Values | Effect |
|-------|--------|--------|
| `seats` | `4`, `5`, `big` | Filter. Other kinds are dimmed, and the available count covers only this kind. Invalid values are ignored. |
| `seat` | seat `pk` | Selects a seat (dashed ring) and usually opens its sheet. |
| `booked` | any (presence) | With `seat` = your seat: show "Your seat has been booked!". |
| `extended` | any (presence) | With `seat` = your seat: show "Your booking has been extended!". |
| `canceled` | any (presence) | With `seat` = a free seat: show "Your booking has been canceled". |

**Which sheet is shown** (first match wins):

| Condition | Sheet |
|-----------|-------|
| `seat` is yours and `booked` is set | `booked` |
| `seat` is yours and `extended` is set | `extended` |
| `seat` is yours | `cancel` (want to cancel?) |
| `seat` is taken by someone else or occupied | `taken` |
| `seat` is free and `canceled` is set | `canceled` |
| `seat` is free | `offer` (want to book?) |
| no sheet yet, your booking has ≤ 2 min left, and you haven't declined | `expiring` (want to extend?) |
| no sheet yet, and your booking has expired without you being told | `ended` |

**Side effect (the only one on a GET):** when the `ended` sheet is shown, the
expired booking's `booked_by`/`booked_until` are cleared, so the notice appears
once.

**Responses:** `200 text/html`. The page embeds the scripts described in
[ARCHITECTURE § 3](./ARCHITECTURE.md#3-ui-model-the-url-is-the-ui-state).

Each seat in the HTML is
`<a class="seat …" data-id="<pk>" data-state="free|taken|mine" data-name="Seat N" href="?seat=<pk>…">`.

## GET `/healthz`

Liveness for container healthchecks. Does **not** touch the database.

- `200 text/plain` → `ok`
- Subject to `ALLOWED_HOSTS` like everything else. `docker/healthcheck.py` sends
  the first allowed host as `Host`.

## POST `/seats/<pk>/book/`

Book seat `<pk>` for **10 minutes** (`BOOKING_LENGTH`).

**Form fields**

| Field | Required | Meaning |
|-------|----------|---------|
| `csrfmiddlewaretoken` | yes | CSRF |
| `seats` | no | Current filter, kept in the redirect (`4`/`5`/`big`; others dropped) |

**Behaviour**

1. Creates a session if the client has none.
2. Atomically books if the seat is not occupied and has no live booking by
   someone else. Rebooking your own seat restarts its 10 minutes.
3. On success, releases any **other** seat this session had booked, and
   broadcasts a change.

**Responses**

| Case | Status | Location |
|------|--------|----------|
| Booked | 302 | `/?seat=<pk>&booked=1[&seats=…]` |
| Seat occupied or held by someone else | 302 | `/?seat=<pk>[&seats=…]` (renders the `taken` sheet) |
| Unknown `<pk>` | 404 | |
| Not POST | 405 | |
| Missing/bad CSRF | 403 | |

## POST `/seats/<pk>/cancel/`

Cancel **your** live booking on `<pk>`.

Fields: `csrfmiddlewaretoken`, optional `seats`.

| Case | Status | Location |
|------|--------|----------|
| Canceled (broadcasts) | 302 | `/?seat=<pk>&canceled=1[&seats=…]` |
| Not yours, expired, or no session | 302 | `/?seat=<pk>[&seats=…]` (nothing changes) |
| Unknown `<pk>` / not POST / bad CSRF | 404 / 405 / 403 | |

## POST `/seats/<pk>/extend/`

Answer the "want to extend?" prompt for **your** live booking on `<pk>`.

| Field | Required | Meaning |
|-------|----------|---------|
| `csrfmiddlewaretoken` | yes | CSRF |
| `seats` | no | Filter to keep |
| `decline` | no | Any non-empty value means **No** |

| Case | Status | Location | Effect |
|------|--------|----------|--------|
| Extend (no `decline`) | 302 | `/?seat=<pk>&extended=1[&seats=…]` | `booked_until = now + 10 min`; broadcasts |
| Decline | 302 | `/[?seats=…]` | Session remembers the decline for this booking's end time; the prompt won't return for it |
| Not yours / expired / no session | 302 | `/?seat=<pk>[&seats=…]` (or `/` when declining) | nothing |
| Unknown `<pk>` / not POST / bad CSRF | 404 / 405 / 403 | | |

Extending sets the end to **now + 10 min**; it does not add 10 minutes to the
old end time.

---

## WebSocket `/ws/seats/`

Server-push channel for live seat states. Implemented by
`SeatConsumer` (`src/core/consumers.py`).

**Connecting**

- URL: `ws://<host>/ws/seats/`, or `wss://` over HTTPS.
- **Origin check:** the `Origin` header's host must be in `ALLOWED_HOSTS`
  (`AllowedHostsOriginValidator`); otherwise the handshake is rejected. In
  `DEBUG`, an empty `ALLOWED_HOSTS` allows localhost.
- **Identity:** the `sessionid` cookie, if sent, makes your seat show as `mine`.
  Without it you are an anonymous viewer. Your session is read when the socket
  connects; after booking, the page reloads and reconnects, which picks up the
  new session.

**Server → client message** (the only message type):

```json
{
  "seats": {
    "1": "free",
    "2": "taken",
    "17": "mine"
  }
}
```

- Keys: seat `pk` as a string; **every** seat is included (full snapshot).
- Values: `free`, `taken` (occupied, or booked by someone else), `mine` (your
  live booking).

**When a snapshot is sent**

1. Immediately after the connection is accepted.
2. After any committed change: book, cancel, extend, or any `Seat` save/delete
   (e.g. admin).
3. When the earliest upcoming booking expires (≈250 ms after `booked_until`),
   even though nothing was written.

Nothing is sent when nothing changed.

**Client → server:** nothing is expected. Valid JSON text frames are ignored, and
binary frames are dropped. Malformed JSON raises in the consumer and closes the
connection, so don't send any.

**Reconnect:** the bundled client retries with exponential backoff (1 s, doubling
up to 30 s) and relies on the on-connect snapshot to catch up. It sets
`<body data-live="on|off">` to reflect the connection.

**Internal channel-layer contract** (for code that wants to trigger updates):

| Item | Value |
|------|-------|
| Group | `seats` (`core.realtime.GROUP`) |
| Event | `{"type": "seats.changed"}` → handled by `SeatConsumer.seats_changed` |
| Helper | `core.realtime.notify_seats_changed()`: sends after the current transaction commits |

Call the helper after any write done with `QuerySet.update()` (which skips
signals). `Model.save()`/`delete()` on `Seat` notify automatically.

---

## `/admin/`

Standard Django admin. Needs a staff user (`manage.py createsuperuser`).

- **Tables:** name, kind, with an inline list of their seats.
- **Seats:** list shows seat, table, occupied, booked-until. `is_occupied` is
  editable in the list. Filters: occupied, table kind. Every save pushes a live
  update.
