import math
from datetime import timedelta
from urllib.parse import urlencode

from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import Seat, Table
from .realtime import notify_seats_changed

BOOKING_LENGTH = timedelta(minutes=10)
# Ask to extend once the booking has this little time left.
EXTEND_PROMPT_AT = timedelta(minutes=2)
# Session key remembering "No" to the extend prompt (per booking end time).
EXTEND_DECLINED = "extend_declined_for"


def healthz(request):
    """Liveness for container healthchecks; deliberately skips the DB."""
    return HttpResponse("ok", content_type="text/plain")


def _clean_option(value):
    return value if value in Table.Kind.values else ""


def floor_plan(request):
    option = _clean_option(request.GET.get("seats", ""))
    selected_id = request.GET.get("seat")
    me = request.session.session_key
    now = timezone.now()

    seats = list(Seat.objects.select_related("table"))
    selected = my_seat = ended_seat = None
    for seat in seats:
        seat.state = seat.state_for(me, now)
        seat.matches = not option or seat.table.kind == option
        seat.mine = seat.state == "mine"
        seat.taken = seat.state == "taken"
        seat.selected = str(seat.pk) == selected_id
        if seat.selected:
            selected = seat
        if seat.mine:
            my_seat = seat
        elif me and seat.booked_by == me and seat.booked_until:
            ended_seat = seat  # our booking ran out and we haven't been told yet

    # Your own booking still counts against availability.
    available = sum(1 for s in seats if s.matches and not (s.taken or s.mine))

    # Which bottom sheet to show, if any.
    sheet = None
    if selected:
        if selected.mine:
            if "booked" in request.GET:
                sheet = "booked"
            elif "extended" in request.GET:
                sheet = "extended"
            else:
                sheet = "cancel"
        elif selected.taken:
            sheet = "taken"
        else:
            sheet = "canceled" if "canceled" in request.GET else "offer"

    minutes_left = seconds_left = reload_in = None
    if my_seat:
        time_left = my_seat.booked_until - now
        seconds_left = max(0, int(time_left.total_seconds()))
        minutes_left = math.ceil(time_left.total_seconds() / 60)
        declined = request.session.get(EXTEND_DECLINED) == my_seat.booked_until.isoformat()
        if time_left <= EXTEND_PROMPT_AT and not declined:
            if sheet is None:
                sheet = "expiring"
                my_seat.selected = True
            reload_in = time_left
        elif declined:
            reload_in = time_left
        else:
            reload_in = time_left - EXTEND_PROMPT_AT

    if ended_seat and sheet is None:
        sheet = "ended"
        selected = ended_seat
        ended_seat.selected = True
        # Show "session ended" only once: forget the expired booking.
        Seat.objects.filter(
            pk=ended_seat.pk, booked_by=me, booked_until__lte=now
        ).update(booked_by="", booked_until=None)
        request.session.pop(EXTEND_DECLINED, None)

    return render(request, "core/floor_plan.html", {
        "main_seats": [s for s in seats if s.table.kind != Table.Kind.BIG],
        "big_seats": [s for s in seats if s.table.kind == Table.Kind.BIG],
        "available": available,
        "option": option,
        "options": Table.Kind.choices,
        "selected": selected,
        "my_seat": my_seat,
        "minutes_left": minutes_left,
        "seconds_left": seconds_left,
        "sheet": sheet,
        # The page reloads itself when the extend prompt is due / booking expires.
        "reload_in_ms": int(reload_in.total_seconds() * 1000) + 500 if reload_in else None,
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
            notify_seats_changed()

    return _back_to_seat(request, seat, booked=got_it)


@require_POST
def cancel_booking(request, pk):
    seat = get_object_or_404(Seat, pk=pk)
    me = request.session.session_key
    canceled = me is not None and (
        Seat.objects.filter(pk=seat.pk, booked_by=me, booked_until__gt=timezone.now())
        .update(booked_by="", booked_until=None)
    )
    if canceled:
        notify_seats_changed()
    return _back_to_seat(request, seat, canceled=canceled)


@require_POST
def extend_booking(request, pk):
    seat = get_object_or_404(Seat, pk=pk)
    me = request.session.session_key
    now = timezone.now()
    mine = Seat.objects.filter(pk=seat.pk, booked_by=me, booked_until__gt=now) if me else Seat.objects.none()

    if request.POST.get("decline"):
        if booking := mine.first():
            request.session[EXTEND_DECLINED] = booking.booked_until.isoformat()
        return _to_floor_plan(request)

    extended = mine.update(booked_until=now + BOOKING_LENGTH)
    if extended:
        notify_seats_changed()  # other viewers' expiry timers need the new end time
    return _back_to_seat(request, seat, extended=extended)


def _back_to_seat(request, seat, **flags):
    """Redirect to the floor plan with `seat` selected, keeping the filter."""
    return _to_floor_plan(request, seat=seat.pk, **{f: 1 for f, on in flags.items() if on})


def _to_floor_plan(request, **params):
    if option := _clean_option(request.POST.get("seats", "")):
        params["seats"] = option
    # Keep seat first for readable URLs.
    params = dict(sorted(params.items(), key=lambda kv: kv[0] != "seat"))
    return redirect(f"{reverse('core:floor_plan')}?{urlencode(params)}")
