import math
from datetime import timedelta
from urllib.parse import urlencode

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import Seat, Table

BOOKING_LENGTH = timedelta(minutes=10)


def _clean_option(value):
    return value if value in Table.Kind.values else ""


def floor_plan(request):
    option = _clean_option(request.GET.get("seats", ""))
    selected_id = request.GET.get("seat")
    me = request.session.session_key
    now = timezone.now()

    seats = list(Seat.objects.select_related("table"))
    selected = my_seat = None
    for seat in seats:
        booked = seat.is_booked(now)
        seat.matches = not option or seat.table.kind == option
        seat.mine = booked and me is not None and seat.booked_by == me
        seat.taken = seat.is_occupied or (booked and not seat.mine)
        seat.selected = str(seat.pk) == selected_id
        if seat.selected:
            selected = seat
        if seat.mine:
            my_seat = seat

    # Your own booking still counts against availability.
    available = sum(1 for s in seats if s.matches and not (s.taken or s.mine))

    # Which bottom sheet to show, if any.
    sheet = None
    if selected:
        if selected.mine:
            sheet = "booked" if "booked" in request.GET else "cancel"
        elif selected.taken:
            sheet = "taken"
        else:
            sheet = "canceled" if "canceled" in request.GET else "offer"

    minutes_left = None
    if my_seat:
        minutes_left = math.ceil((my_seat.booked_until - now).total_seconds() / 60)

    return render(request, "core/floor_plan.html", {
        "main_seats": [s for s in seats if s.table.kind != Table.Kind.BIG],
        "big_seats": [s for s in seats if s.table.kind == Table.Kind.BIG],
        "available": available,
        "option": option,
        "options": Table.Kind.choices,
        "selected": selected,
        "my_seat": my_seat,
        "minutes_left": minutes_left,
        "sheet": sheet,
    })


@require_POST
def book_seat(request, pk):
    seat = get_object_or_404(Seat, pk=pk)
    if not request.session.session_key:
        request.session.save()
    me = request.session.session_key
    now = timezone.now()

    is_free = Q(booked_until__isnull=True) | Q(booked_until__lte=now) | Q(booked_by=me)
    with transaction.atomic():
        # Conditional update so two people can't grab the same seat.
        got_it = (
            Seat.objects.filter(pk=seat.pk, is_occupied=False)
            .filter(is_free)
            .update(booked_by=me, booked_until=now + BOOKING_LENGTH)
        )
        if got_it:
            # One booking per person: booking a new seat releases the old one.
            Seat.objects.filter(booked_by=me).exclude(pk=seat.pk).update(
                booked_by="", booked_until=None
            )

    return _back_to_seat(request, seat, booked=got_it)


@require_POST
def cancel_booking(request, pk):
    seat = get_object_or_404(Seat, pk=pk)
    me = request.session.session_key
    canceled = me is not None and (
        Seat.objects.filter(pk=seat.pk, booked_by=me, booked_until__gt=timezone.now())
        .update(booked_by="", booked_until=None)
    )
    return _back_to_seat(request, seat, canceled=canceled)


def _back_to_seat(request, seat, **flags):
    """Redirect to the floor plan with `seat` selected, keeping the filter."""
    params = {"seat": seat.pk}
    if option := _clean_option(request.POST.get("seats", "")):
        params["seats"] = option
    params.update({flag: 1 for flag, on in flags.items() if on})
    return redirect(f"{reverse('core:floor_plan')}?{urlencode(params)}")
