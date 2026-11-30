from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Seat, Table

HOME = reverse("core:floor_plan")


def extend_url(seat):
    return reverse("core:extend_booking", args=[seat.pk])


def cancel_url(seat):
    return reverse("core:cancel_booking", args=[seat.pk])


def book_url(seat):
    return reverse("core:book_seat", args=[seat.pk])


class FloorPlanTests(TestCase):
    # The seed migrations create and number the default layout.

    def test_default_layout_seeded_and_numbered(self):
        self.assertEqual(Seat.objects.count(), 57)
        self.assertEqual(Seat.objects.filter(table__kind=Table.Kind.BIG).count(), 4)
        self.assertEqual(Seat.objects.order_by("number").first().number, 1)

    def test_available_counts_free_seats(self):
        Seat.objects.filter(pk__in=Seat.objects.values("pk")[:5]).update(is_occupied=True)
        self.assertEqual(self.client.get(HOME).context["available"], 52)

    def test_filter_by_option(self):
        resp = self.client.get(HOME, {"seats": "big"})
        self.assertEqual(resp.context["available"], 4)

    def test_unknown_option_ignored(self):
        self.assertEqual(self.client.get(HOME, {"seats": "nope"}).context["option"], "")

    def test_selecting_free_seat_offers_booking(self):
        seat = Seat.objects.first()
        resp = self.client.get(HOME, {"seat": seat.pk})
        self.assertEqual(resp.context["sheet"], "offer")
        self.assertContains(resp, "want to book?")


class BookingTests(TestCase):
    def setUp(self):
        self.seat, self.other = Seat.objects.all()[:2]

    def test_book_seat(self):
        resp = self.client.post(book_url(self.seat), {"seats": "5"})
        self.assertRedirects(resp, f"/?seat={self.seat.pk}&seats=5&booked=1")

        resp = self.client.get(resp.url)
        self.assertEqual(resp.context["sheet"], "booked")
        self.assertEqual(resp.context["minutes_left"], 10)
        self.assertEqual(resp.context["available"], 11)  # 12 five-seat-table seats, minus ours
        self.assertContains(resp, "Your seat has been booked!")

    def test_selecting_own_seat_offers_cancel(self):
        self.client.post(book_url(self.seat))
        resp = self.client.get(HOME, {"seat": self.seat.pk})
        self.assertEqual(resp.context["sheet"], "cancel")
        self.assertContains(resp, "your seat")
        self.assertContains(resp, "want to cancel booking?")

    def test_cancel_booking(self):
        self.client.post(book_url(self.seat))
        resp = self.client.post(cancel_url(self.seat), {"seats": "4"})
        self.assertRedirects(resp, f"/?seat={self.seat.pk}&seats=4&canceled=1",
                             fetch_redirect_response=False)
        self.seat.refresh_from_db()
        self.assertFalse(self.seat.is_booked())

        resp = self.client.get(resp.url)
        self.assertEqual(resp.context["sheet"], "canceled")
        self.assertContains(resp, "Your booking has been canceled")
        # Tapping another seat afterwards must not carry the flag along.
        self.assertContains(resp, f'href="?seat={self.other.pk}&amp;seats=4"')

    def test_cannot_cancel_someone_elses_booking(self):
        self.client.post(book_url(self.seat))
        rival = self.client_class()
        resp = rival.post(cancel_url(self.seat))
        self.assertNotIn("canceled=1", resp.url)
        self.seat.refresh_from_db()
        self.assertTrue(self.seat.is_booked())

    def test_cancel_without_session_is_noop(self):
        resp = self.client.post(cancel_url(self.seat))
        self.assertNotIn("canceled=1", resp.url)

    def test_booking_another_seat_releases_previous(self):
        self.client.post(book_url(self.seat))
        self.client.post(book_url(self.other))
        self.seat.refresh_from_db()
        self.assertFalse(self.seat.is_booked())
        self.other.refresh_from_db()
        self.assertTrue(self.other.is_booked())

    def test_cannot_book_seat_someone_else_holds(self):
        self.client.post(book_url(self.seat))
        rival = self.client_class()
        resp = rival.post(book_url(self.seat))
        self.assertNotIn("booked=1", resp.url)
        self.assertEqual(rival.get(resp.url).context["sheet"], "taken")

    def test_cannot_book_occupied_seat(self):
        Seat.objects.filter(pk=self.seat.pk).update(is_occupied=True)
        resp = self.client.post(book_url(self.seat))
        self.assertNotIn("booked=1", resp.url)

    def test_expired_booking_frees_seat(self):
        Seat.objects.filter(pk=self.seat.pk).update(
            booked_by="someone-else", booked_until=timezone.now() - timedelta(seconds=1)
        )
        self.assertEqual(self.client.get(HOME).context["available"], 57)
        resp = self.client.post(book_url(self.seat))
        self.assertIn("booked=1", resp.url)

    def test_book_requires_post(self):
        self.assertEqual(self.client.get(book_url(self.seat)).status_code, 405)


class ExtendTests(TestCase):
    def setUp(self):
        self.seat = Seat.objects.first()
        self.client.post(book_url(self.seat))

    def expire_in(self, **delta):
        Seat.objects.filter(pk=self.seat.pk).update(booked_until=timezone.now() + timedelta(**delta))

    def test_no_prompt_with_plenty_of_time(self):
        resp = self.client.get(HOME)
        self.assertIsNone(resp.context["sheet"])
        # Reload scheduled for when the prompt is due (~8 min).
        self.assertAlmostEqual(resp.context["reload_in_ms"], 8 * 60_000, delta=5_000)

    def test_prompt_near_expiry(self):
        self.expire_in(seconds=90)
        resp = self.client.get(HOME)
        self.assertEqual(resp.context["sheet"], "expiring")
        self.assertContains(resp, "your booking ends in 2 minutes")
        self.assertContains(resp, "want to extend?")

    def test_prompt_does_not_override_other_sheets(self):
        self.expire_in(seconds=90)
        other = Seat.objects.exclude(pk=self.seat.pk).first()
        self.assertEqual(self.client.get(HOME, {"seat": other.pk}).context["sheet"], "offer")

    def test_extend(self):
        self.expire_in(seconds=90)
        resp = self.client.post(extend_url(self.seat), {"seats": "4"})
        self.assertRedirects(resp, f"/?seat={self.seat.pk}&extended=1&seats=4",
                             fetch_redirect_response=False)
        resp = self.client.get(resp.url)
        self.assertEqual(resp.context["sheet"], "extended")
        self.assertEqual(resp.context["minutes_left"], 10)
        self.assertContains(resp, "Your booking has been extended!")

    def test_decline_hides_prompt_until_booking_changes(self):
        self.expire_in(seconds=90)
        resp = self.client.post(extend_url(self.seat), {"decline": "1"})
        self.assertRedirects(resp, "/", fetch_redirect_response=False)
        self.assertIsNone(self.client.get(HOME).context["sheet"])
        self.seat.refresh_from_db()
        self.assertTrue(self.seat.is_booked())  # declining doesn't cancel

    def test_cannot_extend_someone_elses_booking(self):
        self.expire_in(seconds=90)
        rival = self.client_class()
        resp = rival.post(extend_url(self.seat))
        self.assertNotIn("extended=1", resp.url)
        self.seat.refresh_from_db()
        self.assertLess(self.seat.booked_until, timezone.now() + timedelta(minutes=2))


class SessionEndedTests(TestCase):
    def setUp(self):
        self.seat = Seat.objects.first()
        self.client.post(book_url(self.seat))
        Seat.objects.filter(pk=self.seat.pk).update(booked_until=timezone.now() - timedelta(seconds=1))

    def test_ended_sheet_shown_once(self):
        resp = self.client.get(HOME)
        self.assertEqual(resp.context["sheet"], "ended")
        self.assertEqual(resp.context["selected"].pk, self.seat.pk)
        self.assertEqual(resp.context["available"], 57)
        self.assertContains(resp, "Your booking session has ended")

        self.assertIsNone(self.client.get(HOME).context["sheet"])

    def test_ended_waits_for_other_sheet(self):
        other = Seat.objects.exclude(pk=self.seat.pk).first()
        self.assertEqual(self.client.get(HOME, {"seat": other.pk}).context["sheet"], "offer")
        self.assertEqual(self.client.get(HOME).context["sheet"], "ended")

    def test_not_shown_to_others(self):
        self.assertIsNone(self.client_class().get(HOME).context["sheet"])

    def test_not_shown_after_rebooking_elsewhere(self):
        other = Seat.objects.exclude(pk=self.seat.pk).first()
        self.client.post(book_url(other))
        self.assertIsNone(self.client.get(HOME).context["sheet"])


class BookingBannerTests(TestCase):
    def test_banner_shows_seat_count_without_booking(self):
        resp = self.client.get(HOME)
        self.assertContains(resp, "Seat Options")
        self.assertNotContains(resp, "Cancel Booking")

    def test_banner_shows_timer_and_cancel_shortcut_with_booking(self):
        seat = Seat.objects.first()
        self.client.post(book_url(seat))
        Seat.objects.filter(pk=seat.pk).update(
            booked_until=timezone.now() + timedelta(minutes=7, seconds=5, milliseconds=500)
        )
        resp = self.client.get(HOME, {"seats": "4"})
        self.assertNotContains(resp, "Seat Options")
        self.assertContains(resp, "07:05")
        self.assertContains(resp, f"{seat}<br>Time Left")
        self.assertContains(resp, f'class="cancel-shortcut" href="?seats=4&amp;seat={seat.pk}"')

    def test_mmss(self):
        from .templatetags.core_extras import mmss
        self.assertEqual(mmss(600), "10:00")
        self.assertEqual(mmss(65), "01:05")
        self.assertEqual(mmss(None), "00:00")
