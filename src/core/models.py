from django.db import models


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
    row = models.PositiveSmallIntegerField()
    col = models.PositiveSmallIntegerField()
    is_occupied = models.BooleanField(default=False)

    class Meta:
        ordering = ["row", "col"]
        constraints = [
            models.UniqueConstraint(fields=["row", "col"], name="unique_seat_position"),
        ]

    def __str__(self):
        return f"Seat r{self.row}c{self.col}"
