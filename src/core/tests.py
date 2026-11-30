from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Seat, Table

HOME = reverse("core:floor_plan")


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
