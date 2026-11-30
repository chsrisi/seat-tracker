"""Tell every connected page that seat states changed."""

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction

GROUP = "seats"


def notify_seats_changed():
    """Broadcast after the current transaction commits (so readers see the change).

    Each consumer then sends its own viewer a fresh snapshot — states are
    per-viewer ("mine" vs "taken"), so we broadcast the nudge, not the data.
    """
    layer = get_channel_layer()
    if layer is None:
        return
    transaction.on_commit(lambda: async_to_sync(layer.group_send)(GROUP, {"type": "seats.changed"}))
