import socket
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.utils import OperationalError


class Command(BaseCommand):
    help = (
        "Wait until the database host name resolves and the database accepts "
        "connections. Useful when the DB is another container that may start "
        "later, or lives on a separate docker network. No-op for SQLite."
    )

    def add_arguments(self, parser):
        parser.add_argument("--timeout", type=int, default=settings.DB_WAIT_TIMEOUT,
                            help="seconds (default: DB_WAIT_TIMEOUT, %(default)s)")

    def handle(self, *args, timeout, **options):
        db = settings.DATABASES["default"]
        if "sqlite" in db["ENGINE"]:
            return

        host, port = db["HOST"], int(db.get("PORT") or 5432)
        deadline = time.monotonic() + timeout
        stage = None

        while True:
            try:
                addrs = sorted({ai[4][0] for ai in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)})
                if stage != "connect":
                    stage = "connect"
                    self.stdout.write(f"DB host {host!r} resolves to {', '.join(addrs)}; connecting...")
                connection.ensure_connection()
                self.stdout.write(self.style.SUCCESS(f"Database at {host}:{port} is up."))
                return
            except socket.gaierror as exc:
                if stage != "resolve":
                    stage = "resolve"
                    self.stdout.write(
                        f"Waiting for DB host {host!r} to resolve ({exc.strerror}). "
                        "Separate DB container? Make sure both are on the same network."
                    )
                error = f"DB host {host!r} does not resolve"
            except OperationalError as exc:
                connection.close()
                error = f"database at {host}:{port} not accepting connections: {exc}".strip()

            if time.monotonic() > deadline:
                raise CommandError(f"Gave up after {timeout}s: {error}")
            time.sleep(1)
