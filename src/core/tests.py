from django.test import TestCase
from django.urls import reverse

from .models import Seat, Table


class FloorPlanTests(TestCase):
    # The seed migration creates the default layout.

    def test_default_layout_seeded(self):
        self.assertEqual(Seat.objects.count(), 57)
        self.assertEqual(Seat.objects.filter(table__kind=Table.Kind.BIG).count(), 4)

    def test_available_counts_all_free_seats(self):
        Seat.objects.filter(pk__in=Seat.objects.values("pk")[:5]).update(is_occupied=True)
        resp = self.client.get(reverse("core:floor_plan"))
        self.assertEqual(resp.context["available"], 52)

    def test_filter_by_option(self):
        resp = self.client.get(reverse("core:floor_plan"), {"seats": "big"})
        self.assertEqual(resp.context["available"], 4)
        self.assertEqual(resp.context["option"], "big")

    def test_unknown_option_ignored(self):
        resp = self.client.get(reverse("core:floor_plan"), {"seats": "nope"})
        self.assertEqual(resp.context["option"], "")

    def test_toggle_seat_keeps_filter(self):
        seat = Seat.objects.first()
        resp = self.client.post(reverse("core:toggle_seat", args=[seat.pk]), {"seats": "4"})
        self.assertRedirects(resp, "/?seats=4")
        seat.refresh_from_db()
        self.assertTrue(seat.is_occupied)
