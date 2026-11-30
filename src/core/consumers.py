import asyncio

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.utils import timezone

from .models import Seat
from .realtime import GROUP


class SeatConsumer(AsyncJsonWebsocketConsumer):
    """Pushes `{"seats": {id: "free"|"taken"|"mine"}}` to one viewer.

    Sent on connect, whenever anything changes (see realtime.notify_seats_changed),
    and when the next booking expires — expiry writes nothing, so nobody would
    announce it otherwise. Read-only: never touches the DB beyond SELECTs.
    """

    async def connect(self):
        self.expiry_task = None
        await self.channel_layer.group_add(GROUP, self.channel_name)
        await self.accept()
        await self.send_snapshot()

    async def disconnect(self, code):
        self._cancel_expiry_task()
        await self.channel_layer.group_discard(GROUP, self.channel_name)

    async def seats_changed(self, event):
        await self.send_snapshot()

    async def send_snapshot(self):
        states, next_expiry = await self._load()
        await self.send_json({"seats": states})
        self._schedule_expiry(next_expiry)

    @database_sync_to_async
    def _load(self):
        me = self.scope["session"].session_key
        now = timezone.now()
        seats = list(Seat.objects.only("is_occupied", "booked_by", "booked_until"))
        states = {str(s.pk): s.state_for(me, now) for s in seats}
        upcoming = [s.booked_until for s in seats if s.booked_until and s.booked_until > now]
        return states, min(upcoming, default=None)

    def _schedule_expiry(self, when):
        self._cancel_expiry_task()
        if when is not None:
            delay = max(0.0, (when - timezone.now()).total_seconds()) + 0.25
            self.expiry_task = asyncio.create_task(self._resend_after(delay))

    async def _resend_after(self, delay):
        await asyncio.sleep(delay)
        self.expiry_task = None  # don't cancel ourselves when rescheduling
        await self.send_snapshot()

    def _cancel_expiry_task(self):
        if self.expiry_task is not None:
            self.expiry_task.cancel()
            self.expiry_task = None
