from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .models import Seat, Table


def floor_plan(request):
    option = request.GET.get("seats", "")
    if option not in Table.Kind.values:
        option = ""

    seats = list(Seat.objects.select_related("table"))
    for seat in seats:
        seat.matches = not option or seat.table.kind == option

    available = sum(1 for s in seats if s.matches and not s.is_occupied)

    return render(request, "core/floor_plan.html", {
        "main_seats": [s for s in seats if s.table.kind != Table.Kind.BIG],
        "big_seats": [s for s in seats if s.table.kind == Table.Kind.BIG],
        "available": available,
        "option": option,
        "options": Table.Kind.choices,
    })


@require_POST
def toggle_seat(request, pk):
    seat = get_object_or_404(Seat, pk=pk)
    seat.is_occupied = not seat.is_occupied
    seat.save(update_fields=["is_occupied"])
    url = "/"
    if option := request.POST.get("seats"):
        url += f"?seats={option}"
    return redirect(url)
