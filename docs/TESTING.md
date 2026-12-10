# Testing

52 tests in four modules, all under `src/core/`. They run with Django's test
runner. Setup for running locally: [OPERATIONS § 1](./OPERATIONS.md#1-local-development-no-docker).
The behaviour they protect is specified in [SYSTEM_REFERENCE](./SYSTEM_REFERENCE.md).

## Running

```sh
uv run playwright install firefox                          # once, for browser tests
uv run python manage.py test core                          # everything (~12 s)
uv run python manage.py test core --exclude-tag=browser    # skip Playwright (~1 s)
uv run python manage.py test core.tests_ws                 # one module
uv run python manage.py test core.tests.BookingTests.test_book_seat   # one test
SCREENSHOTS=shots uv run python manage.py test core.tests_browser    # + PNGs in shots/
```

Needs the dev `.env` (`cp .env.example .env`): settings refuse to load without
`DJANGO_DEBUG=true` or a secret key, and the browser tests need `localhost` in
`DJANGO_ALLOWED_HOSTS`.

## How the suites are set up

| Module | Base class | DB | Why |
|--------|------------|----|-----|
| `tests.py` | `TestCase` | transaction rolled back per test | fast; views via the test client |
| `tests_ws.py` | `TransactionTestCase` | real commits, flushed per test | the consumer reads from another thread, and `on_commit` notifications must fire |
| `tests_config.py` | `SimpleTestCase` | none | pure functions and files |
| `tests_browser.py` | `ChannelsLiveServerTestCase`, tag `browser` | real server in a **separate process** | real Firefox over HTTP and websockets |

Things worth knowing:

- **Seed data:** migrations seed the 57-seat layout, so `TestCase` tests see it.
  `TransactionTestCase` and live-server tests flush the DB after each test,
  so their `setUp` re-runs `layout.seed()` when the table is empty.
  (`serialized_rollback` did not restore it in this setup.)
- **Test database is a file**, `test_db.sqlite3` (`DATABASES.default.TEST.NAME`),
  because the Channels live server runs in another process and can't share an
  in-memory DB. It is created and destroyed per run and gitignored.
- **Browser tests** skip themselves if Playwright isn't installed. They set
  `DJANGO_ALLOW_ASYNC_UNSAFE` because Playwright's sync API runs an event loop.
- **Websocket tests** use the app *without* `AllowedHostsOriginValidator` (tests
  run with `DEBUG=False` and no hosts); the browser tests cover the full stack.
  The `@closes_sockets` decorator disconnects communicators on the test's own
  event loop, because Django async tests have no `addAsyncCleanup`.
- Time-dependent rules are tested by writing `booked_until` directly, not by
  sleeping. The one exception is the expiry push, which waits ≈1 s.

## What each test does

### `tests.py`: views and booking rules

**FloorPlanTests**

| Test | Verifies |
|------|----------|
| `test_default_layout_seeded_and_numbered` | Migrations create 57 seats, 4 of them at the big table, numbered from 1. |
| `test_available_counts_free_seats` | The header count excludes occupied seats (57 − 5 = 52). |
| `test_filter_by_option` | `?seats=big` counts only big-table seats (4). |
| `test_unknown_option_ignored` | An invalid `?seats=` falls back to no filter. |
| `test_selecting_free_seat_offers_booking` | `?seat=<free>` shows the `offer` sheet ("want to book?"). |

**BookingTests**

| Test | Verifies |
|------|----------|
| `test_book_seat` | POST book → redirect with `booked=1` and the filter kept; the `booked` sheet shows 10 minutes; count drops. |
| `test_selecting_own_seat_offers_cancel` | Tapping your seat shows the `cancel` sheet and the "your seat" tag. |
| `test_cancel_booking` | Cancel frees the seat, redirects with `canceled=1`, shows the `canceled` sheet; links afterwards don't carry the flag. |
| `test_cannot_cancel_someone_elses_booking` | Another session's cancel is a no-op. |
| `test_cancel_without_session_is_noop` | Cancel with no session does nothing. |
| `test_booking_another_seat_releases_previous` | One booking per session: the old seat is released. |
| `test_cannot_book_seat_someone_else_holds` | A second visitor is refused and sees the `taken` sheet. |
| `test_cannot_book_occupied_seat` | Staff-occupied seats can't be booked. |
| `test_expired_booking_frees_seat` | A booking past `booked_until` counts as free and can be rebooked. |
| `test_book_requires_post` | GET on the book URL → 405. |

**ExtendTests**

| Test | Verifies |
|------|----------|
| `test_no_prompt_with_plenty_of_time` | No prompt with 10 min left; the page schedules its reload ~8 min out. |
| `test_prompt_near_expiry` | With ≤ 2 min left, the `expiring` sheet shows "ends in 2 minutes / want to extend?". |
| `test_prompt_does_not_override_other_sheets` | An open sheet (e.g. `offer`) takes precedence over the prompt. |
| `test_extend` | Extend → redirect with `extended=1`, the `extended` sheet, 10 minutes again. |
| `test_decline_hides_prompt_until_booking_changes` | "No" keeps the booking and suppresses the prompt. |
| `test_cannot_extend_someone_elses_booking` | Another session can't extend your booking. |

**SessionEndedTests**

| Test | Verifies |
|------|----------|
| `test_ended_sheet_shown_once` | After expiry, the next load shows `ended` with the seat selected and free; the load after that doesn't. |
| `test_ended_waits_for_other_sheet` | If another sheet is open, `ended` waits until it closes. |
| `test_not_shown_to_others` | Other visitors never see your `ended` notice. |
| `test_not_shown_after_rebooking_elsewhere` | Booking another seat clears the stale booking, so no notice. |

**BookingBannerTests**

| Test | Verifies |
|------|----------|
| `test_banner_shows_seat_count_without_booking` | Without a booking: count + Seat Options, no cancel shortcut. |
| `test_banner_shows_timer_and_cancel_shortcut_with_booking` | With a booking: `MM:SS` timer, "Seat N / Time Left", and a Cancel Booking link to `?seat=<yours>` keeping the filter. |
| `test_mmss` | The `mmss` filter: 600→`10:00`, 65→`01:05`, None→`00:00`. |

### `tests_ws.py`: websocket consumer

| Test | Verifies |
|------|----------|
| `test_snapshot_on_connect` | Connecting yields all 57 seats, all `free`. |
| `test_booking_pushes_to_everyone_personalised` | After a booking, a stranger receives `taken`; the booker's own socket sees `mine`. |
| `test_cancel_pushes` | Cancelling pushes `free`. |
| `test_admin_style_save_pushes` | `Seat.save()` (as the admin does) pushes via the signal. |
| `test_expiry_pushes_without_any_write` | A booking expiring in 1 s is pushed as `free` with no DB write (consumer timer). |
| `test_nothing_sent_without_changes` | No messages when nothing changes. |
| `test_disconnect_cancels_expiry_timer` | Disconnecting leaves no pending expiry task. |

### `tests_config.py`: configuration and deployment files

| Test | Verifies |
|------|----------|
| `test_plain_value_and_default` | `env()` reads variables and falls back to defaults. |
| `test_file_variant_wins_and_is_stripped` | `NAME_FILE` overrides `NAME`, with whitespace trimmed (Docker secrets). |
| `test_unreadable_file_is_a_clear_error` | A bad `_FILE` path raises `ImproperlyConfigured` naming it. |
| `test_bool_and_list` | `env_bool` / `env_list` parsing and defaults. |
| `test_noop_for_sqlite` | `wait_for_db` does nothing on SQLite. |
| `test_unresolvable_host_times_out_with_hint` | An unresolvable host fails with "does not resolve" and a same-network hint. |
| `test_scripts_are_executable` | `docker/entrypoint.sh` and `init-secrets.sh` keep their executable bit. |
| `test_secrets_and_env_never_enter_the_image` | `.dockerignore` excludes `.env` and `secrets/`. |
| `test_dev_env_template_serves_localhost` | `.env.example` gives debug, `localhost` allowed, SQLite. |
| `test_prod_env_template_selects_the_prod_stack` | `.env.prod.example` selects both compose files, no debug, bundled db profile + host. |
| `test_dev_stack_needs_no_secrets_or_tunnel` | `compose.yaml` has no secrets or cloudflared; `compose.prod.yaml` has the tunnel. |
| `test_dev_ports_are_configurable_and_local_by_default` | Dev ports come from `WEB_BIND`/`WEB_PORT`/`DB_PORT`, on `127.0.0.1` by default. |
| `test_dev_web_and_db_share_credentials` | `web` and `db` use the same `POSTGRES_*` variables and defaults. |
| `test_prod_drops_dev_settings` | `compose.prod.yaml` drops the dev command, ports, mounts and environment. |
| `test_prod_requires_a_database_host` | Production refuses to start without `POSTGRES_HOST`. |

### `tests_browser.py`: real Firefox (tag `browser`)

Phones: `small-android` 360×740, `iphone-se` 375×667, `iphone-14` 390×844.

| Test | Verifies |
|------|----------|
| `test_booking_flow_banner_fits` | On each phone, walks floor → offer → booked → timer bar → cancel → canceled. Asserts the top banner fits: no child sticks out or overflows (unless ellipsized), no neighbours overlap, and the label stays at two lines. This catches the oversized-timer regression. |
| `test_other_browsers_see_bookings_live` | Two isolated browsers: Alice books and Bob's untouched page shows the seat `taken` with the count −1 via websocket; Alice cancels and Bob's page reverts. |

## Writing new tests

- View rules → `tests.py` with `TestCase` and the test client; set times by
  updating `booked_until` directly.
- Anything the consumer must push → `tests_ws.py`. Use `self.connect()` /
  `self.snapshot()` and decorate tests with `@closes_sockets`.
- Layout or visual regressions → `tests_browser.py`. Give each scenario its
  own seat so a failure can't leave state that breaks the next one, and use
  `self.shot()` for screenshots.
- New settings → `tests_config.py`, patching `os.environ` with `mock.patch.dict`.
