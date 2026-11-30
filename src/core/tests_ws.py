"""Websocket consumer tests (no browser)."""

import asyncio
import functools
from datetime import timedelta

from asgiref.sync import sync_to_async
from channels.routing import URLRouter
from channels.sessions import SessionMiddlewareStack
from channels.testing import WebsocketCommunicator
from django.conf import settings
from django.test import TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from .layout import seed
from .models import Seat, Table
from .routing import websocket_urlpatterns

# The app minus AllowedHostsOriginValidator (tests run with DEBUG=False and no
# ALLOWED_HOSTS, so it would reject everything; the browser tests cover it).
app = SessionMiddlewareStack(URLRouter(websocket_urlpatterns))


def closes_sockets(test):
    """Disconnect every communicator the test opened, on its own event loop
    (Django's async tests have no addAsyncCleanup)."""
    @functools.wraps(test)
    async def wrapper(self):
        self.comms = []
        try:
            await test(self)
        finally:
            for comm in self.comms:
                await comm.disconnect()
    return wrapper


class SeatConsumerTests(TransactionTestCase):
    # TransactionTestCase: the consumer reads from another thread, so writes
    # must really commit; that also makes on_commit notifications fire.

    def setUp(self):
        if not Seat.objects.exists():  # flushed between tests
            seed(Table, Seat)
        self.seat = Seat.objects.first()

    async def connect(self, session_key=None):
        headers = []
        if session_key:
            headers.append((b"cookie", f"{settings.SESSION_COOKIE_NAME}={session_key}".encode()))
        comm = WebsocketCommunicator(app, "/ws/seats/", headers=headers)
        connected, _ = await comm.connect()
        self.assertTrue(connected)
        self.comms.append(comm)
        return comm

    async def snapshot(self, comm, timeout=2):
        return (await comm.receive_json_from(timeout=timeout))["seats"]

    async def book(self):
        """Book self.seat as a fresh visitor; returns their session key."""
        await sync_to_async(self.client.post)(reverse("core:book_seat", args=[self.seat.pk]))
        return self.client.session.session_key

    @closes_sockets
    async def test_snapshot_on_connect(self):
        comm = await self.connect()
        states = await self.snapshot(comm)
        self.assertEqual(len(states), 57)
        self.assertEqual(set(states.values()), {"free"})

    @closes_sockets
    async def test_booking_pushes_to_everyone_personalised(self):
        stranger = await self.connect()
        await self.snapshot(stranger)

        key = await self.book()
        self.assertEqual((await self.snapshot(stranger))[str(self.seat.pk)], "taken")

        booker = await self.connect(key)
        self.assertEqual((await self.snapshot(booker))[str(self.seat.pk)], "mine")

    @closes_sockets
    async def test_cancel_pushes(self):
        await self.book()
        comm = await self.connect()
        await self.snapshot(comm)
        await sync_to_async(self.client.post)(reverse("core:cancel_booking", args=[self.seat.pk]))
        self.assertEqual((await self.snapshot(comm))[str(self.seat.pk)], "free")

    @closes_sockets
    async def test_admin_style_save_pushes(self):
        comm = await self.connect()
        await self.snapshot(comm)

        def occupy():
            self.seat.is_occupied = True
            self.seat.save()  # post_save signal, like the admin

        await sync_to_async(occupy)()
        self.assertEqual((await self.snapshot(comm))[str(self.seat.pk)], "taken")

    @closes_sockets
    async def test_expiry_pushes_without_any_write(self):
        await self.book()
        await sync_to_async(
            Seat.objects.filter(pk=self.seat.pk).update
        )(booked_until=timezone.now() + timedelta(seconds=1))

        comm = await self.connect()
        self.assertEqual((await self.snapshot(comm))[str(self.seat.pk)], "taken")
        # Nothing writes to the DB at expiry; the consumer's own timer fires.
        self.assertEqual((await self.snapshot(comm, timeout=3))[str(self.seat.pk)], "free")

    @closes_sockets
    async def test_nothing_sent_without_changes(self):
        comm = await self.connect()
        await self.snapshot(comm)
        self.assertTrue(await comm.receive_nothing(timeout=0.5))

    @closes_sockets
    async def test_disconnect_cancels_expiry_timer(self):
        await self.book()
        comm = await self.connect()
        await self.snapshot(comm)
        self.comms.remove(comm)
        await comm.disconnect()
        tasks = [t for t in asyncio.all_tasks() if "_resend_after" in repr(t.get_coro())]
        self.assertEqual(tasks, [])
