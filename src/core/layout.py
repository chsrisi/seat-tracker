"""Default floor plan, matching the "Main Page" mockup.

Main floor is a 6-column grid. Columns 1-2 of rows 1-6 hold the counter block,
so seats fan out wider as you move down the room. The big table sits in its
own zone below the divider (rows 14-15).
"""

# (table name, kind, row, first col, last col)
MAIN_FLOOR = [
    ("Row 1", "5", 1, 4, 6),
    ("Row 2", "5", 2, 3, 6),
    *[(f"Row {r}", "4", r, 3, 6) for r in range(3, 7)],
    *[(f"Row {r}", "4", r, 2, 6) for r in range(7, 12)],
    ("Row 12", "5", 12, 2, 6),
]

BIG_TABLE_ROWS = (14, 15)
BIG_TABLE_COLS = (1, 2)


def seed(Table, Seat):
    """Create the default layout. Takes model classes so migrations can use it."""
    for name, kind, row, first, last in MAIN_FLOOR:
        table = Table.objects.create(name=name, kind=kind)
        Seat.objects.bulk_create(
            Seat(table=table, row=row, col=c) for c in range(first, last + 1)
        )

    big = Table.objects.create(name="Big Table", kind="big")
    Seat.objects.bulk_create(
        Seat(table=big, row=r, col=c) for r in BIG_TABLE_ROWS for c in BIG_TABLE_COLS
    )
