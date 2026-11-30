"""Browser tests (Playwright + Firefox) at phone sizes.

    uv run playwright install firefox                 # once
    uv run python manage.py test core.tests_browser
    SCREENSHOTS=shots uv run python manage.py test core.tests_browser   # also save PNGs
"""

import os
from pathlib import Path
from unittest import skipUnless

from channels.testing import ChannelsLiveServerTestCase
from django.test import tag

from .layout import seed
from .models import Seat, Table

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # dev dependency not installed
    sync_playwright = None

# Playwright's sync API runs an event loop; Django's ORM refuses to run under one.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")

PHONES = {
    "small-android": {"width": 360, "height": 740},
    "iphone-se": {"width": 375, "height": 667},
    "iphone-14": {"width": 390, "height": 844},
}

SHOTS = os.environ.get("SCREENSHOTS")


@tag("browser")
@skipUnless(sync_playwright, "playwright not installed")
class PhoneLayoutTests(ChannelsLiveServerTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.firefox.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        super().tearDownClass()

    def setUp(self):
        # Live-server tests flush the DB between tests, taking the seeded layout with it.
        if not Seat.objects.exists():
            seed(Table, Seat)

    def shot(self, page, name):
        if SHOTS:
            Path(SHOTS).mkdir(parents=True, exist_ok=True)
            page.screenshot(path=f"{SHOTS}/{name}.png")

    def assert_fits(self, page, selector):
        """Every child of `selector` sits inside it, and nothing overflows."""
        problems = page.eval_on_selector(selector, """el => {
            const box = el.getBoundingClientRect();
            const out = [];
            if (el.scrollWidth > el.clientWidth) out.push(`${el.className} overflows`);
            const kids = [...el.children].filter(c => c.offsetParent);
            const name = c => c.className || c.tagName;
            for (const c of kids) {
                const r = c.getBoundingClientRect();
                if (r.left < box.left - 0.5 || r.right > box.right + 0.5)
                    out.push(`${name(c)} sticks out`);
                // Text overflowing its own box (squeezed by flex) also counts.
                if (c.scrollWidth > c.clientWidth + 1 && getComputedStyle(c).textOverflow !== "ellipsis")
                    out.push(`${name(c)} text overflows`);
            }
            // Siblings sit side by side; any horizontal overlap is a collision.
            for (let i = 1; i < kids.length; i++) {
                const a = kids[i - 1].getBoundingClientRect(), b = kids[i].getBoundingClientRect();
                if (a.right > b.left + 0.5) out.push(`${name(kids[i - 1])} overlaps ${name(kids[i])}`);
            }
            // The two-line label must stay two lines.
            const label = el.querySelector(".label");
            const lh = parseFloat(getComputedStyle(label).lineHeight);
            if (label.getBoundingClientRect().height > lh * 2 + 1) out.push("label wraps past 2 lines");
            return out;
        }""")
        self.assertEqual(problems, [])

    def test_booking_flow_banner_fits(self):
        for i, (name, viewport) in enumerate(PHONES.items()):
            with self.subTest(phone=name):
                ctx = self.browser.new_context(viewport=viewport, device_scale_factor=2)
                self.addCleanup(ctx.close)
                page = ctx.new_page()
                page.goto(self.live_server_url)
                self.assert_fits(page, ".banner")
                self.shot(page, f"{name}-1-floor")

                # Own seat per phone, so a failed run can't leave it taken for the next.
                page.locator(".room .seat").nth(15 + i).click()
                page.wait_for_selector(".sheet-offer")
                self.shot(page, f"{name}-2-offer")

                page.get_by_role("button", name="Yes").click()
                page.wait_for_selector(".sheet-booked")
                self.shot(page, f"{name}-3-booked")

                page.locator("a.scrim").click()
                page.wait_for_selector(".banner.booking")
                self.assert_fits(page, ".banner.booking")
                self.shot(page, f"{name}-4-timer")

                page.get_by_role("link", name="Cancel Booking").click()
                page.wait_for_selector(".sheet-cancel")
                self.shot(page, f"{name}-5-cancel")

                page.get_by_role("button", name="Yes").click()
                page.wait_for_selector(".sheet-canceled")
                self.shot(page, f"{name}-6-canceled")

    def test_other_browsers_see_bookings_live(self):
        viewport = PHONES["iphone-14"]
        alice = self.browser.new_context(viewport=viewport)
        bob = self.browser.new_context(viewport=viewport)
        self.addCleanup(alice.close)
        self.addCleanup(bob.close)
        a, b = alice.new_page(), bob.new_page()
        b.goto(self.live_server_url)
        b.wait_for_selector("body[data-live=on]")
        before = int(b.locator(".count").inner_text())

        a.goto(self.live_server_url)
        a.locator(".room .seat").nth(30).click()
        a.get_by_role("button", name="Yes").click()
        a.wait_for_selector(".sheet-booked")

        # Bob never touches his page: the websocket push must update it.
        seat_id = a.locator(".seat.mine").get_attribute("data-id")
        b.wait_for_selector(f'.seat[data-id="{seat_id}"].taken', timeout=8000)
        self.assertEqual(int(b.locator(".count").inner_text()), before - 1)

        # And back when Alice cancels.
        a.locator("a.scrim").click()
        a.get_by_role("link", name="Cancel Booking").click()
        a.get_by_role("button", name="Yes").click()
        b.wait_for_selector(f'.seat[data-id="{seat_id}"]:not(.taken)', timeout=8000)
        self.assertEqual(int(b.locator(".count").inner_text()), before)
        self.shot(b, "live-update-bob")
