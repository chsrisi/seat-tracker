from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .models import Seat
from .realtime import notify_seats_changed


@receiver([post_save, post_delete], sender=Seat)
def seat_changed(sender, **kwargs):
    """Covers admin edits (e.g. marking a walk-in occupied). Views use
    QuerySet.update(), which skips signals, so they notify explicitly."""
    notify_seats_changed()
