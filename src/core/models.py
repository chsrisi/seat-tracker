from django.db import models
from django.utils import timezone


class Table(models.Model):
    """A group of seats that can be filtered on via "Seat Options"."""

    class Kind(models.TextChoices):
        FOUR = "4", "4 Seats"
        FIVE = "5", "5 Seats"
        BIG = "big", "Big Table"

    name = models.CharField(max_length=50)
    kind = models.CharField(max_length=5, choices=Kind.choices)

    def __str__(self):
        return f"{self.name} ({self.get_kind_display()})"


class Seat(models.Model):
    """A single seat. `row`/`col` place it on the floor-plan grid (1-based)."""

    table = models.ForeignKey(Table, related_name="seats", on_delete=models.CASCADE)
    number = models.PositiveSmallIntegerField(unique=True)
    row = models.PositiveSmallIntegerField()
    col = models.PositiveSmallIntegerField()
    # Taken by staff / walk-in, independent of online bookings.
    is_occupied = models.BooleanField(default=False)
    # Active booking: the booker's session key, valid until `booked_until`.
    booked_by = models.CharField(max_length=40, blank=True)
    booked_until = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["row", "col"]
        constraints = [
            models.UniqueConstraint(fields=["row", "col"], name="unique_seat_position"),
        ]

    def __str__(self):
        return f"Seat {self.number}"

    def is_booked(self, now=None):
        return self.booked_until is not None and self.booked_until > (now or timezone.now())

    def state_for(self, session_key, now=None):
        """"mine", "taken" or "free", as seen by the holder of `session_key`."""
        booked = self.is_booked(now)
        if booked and session_key and self.booked_by == session_key:
            return "mine"
        if self.is_occupied or booked:
            return "taken"
        return "free"
