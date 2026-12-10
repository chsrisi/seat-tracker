import os
import re
import tempfile
from io import StringIO
from pathlib import Path
from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, override_settings
from dotenv import dotenv_values

from config.settings import env, env_bool, env_list


class EnvHelperTests(SimpleTestCase):
    def test_plain_value_and_default(self):
        with mock.patch.dict(os.environ, {"X": "1"}, clear=False):
            self.assertEqual(env("X"), "1")
        self.assertEqual(env("SURELY_NOT_SET_ANYWHERE", "d"), "d")

    def test_file_variant_wins_and_is_stripped(self):
        with tempfile.NamedTemporaryFile("w", delete=False) as f:
            f.write("s3cret\n")
        self.addCleanup(os.unlink, f.name)
        with mock.patch.dict(os.environ, {"X": "plain", "X_FILE": f.name}):
            self.assertEqual(env("X"), "s3cret")

    def test_unreadable_file_is_a_clear_error(self):
        with mock.patch.dict(os.environ, {"X_FILE": "/nonexistent/secret"}):
            with self.assertRaisesMessage(ImproperlyConfigured, "X_FILE=/nonexistent/secret"):
                env("X")

    def test_bool_and_list(self):
        with mock.patch.dict(os.environ, {"B": "Yes", "L": " a, b ,,c "}):
            self.assertTrue(env_bool("B"))
            self.assertEqual(env_list("L"), ["a", "b", "c"])
        with mock.patch.dict(os.environ, {"B": ""}):
            self.assertTrue(env_bool("B", default=True))


class WaitForDbTests(SimpleTestCase):
    def test_noop_for_sqlite(self):
        out = StringIO()
        call_command("wait_for_db", stdout=out)
        self.assertEqual(out.getvalue(), "")

    @override_settings(DATABASES={"default": {
        "ENGINE": "django.db.backends.postgresql", "HOST": "no-such-host.invalid", "PORT": "5432",
    }})
    def test_unresolvable_host_times_out_with_hint(self):
        out = StringIO()
        with mock.patch("core.management.commands.wait_for_db.time.sleep"):
            with self.assertRaisesMessage(CommandError, "does not resolve"):
                call_command("wait_for_db", "--timeout=0", stdout=out)
        self.assertIn("same network", out.getvalue())


class DockerFilesTests(SimpleTestCase):
    root = Path(__file__).resolve().parents[2]

    def test_scripts_are_executable(self):
        for script in ("docker/entrypoint.sh", "docker/init-secrets.sh"):
            self.assertTrue(os.access(self.root / script, os.X_OK), script)

    def test_secrets_and_env_never_enter_the_image(self):
        ignored = (self.root / ".dockerignore").read_text().split()
        for entry in (".env", "secrets/"):
            self.assertIn(entry, ignored)


class RunConfigTests(SimpleTestCase):
    """The dev/prod split: .env templates and compose files.

    Compose files are checked as text: no YAML parser in the deps, and the
    `!reset`/`!override` tags are Compose-specific anyway.
    """

    root = Path(__file__).resolve().parents[2]

    def code(self, name):
        """The file's text without full-line comments."""
        lines = (self.root / name).read_text().splitlines()
        return "\n".join(line for line in lines if not line.lstrip().startswith("#"))

    def service(self, name, service):
        """One service's block."""
        match = re.search(rf"^  {service}:\n((?:    .*\n|\n)+)", self.code(name) + "\n", re.M)
        self.assertIsNotNone(match, f"{service} not in {name}")
        return match.group(1)

    def test_dev_env_template_serves_localhost(self):
        values = dotenv_values(self.root / ".env.example")
        with mock.patch.dict(os.environ, values, clear=True):
            self.assertTrue(env_bool("DJANGO_DEBUG"))
            self.assertIn("localhost", env_list("DJANGO_ALLOWED_HOSTS"))
            self.assertIsNone(env("POSTGRES_HOST"))  # SQLite on the host

    def test_prod_env_template_selects_the_prod_stack(self):
        values = dotenv_values(self.root / ".env.prod.example")
        self.assertEqual(values["COMPOSE_FILE"], "compose.yaml:compose.prod.yaml")
        self.assertEqual(values["DJANGO_DEBUG"], "false")
        # Bundled db: the profile and the host only make sense together.
        self.assertEqual(values["COMPOSE_PROFILES"], "bundled-db")
        self.assertEqual(values["POSTGRES_HOST"], "db")

    def test_dev_stack_needs_no_secrets_or_tunnel(self):
        dev = self.code("compose.yaml")
        for prod_only in ("cloudflared", "secrets", "_FILE"):
            self.assertNotIn(prod_only, dev)
        self.assertIn("cloudflared", self.code("compose.prod.yaml"))

    def test_dev_ports_are_configurable_and_local_by_default(self):
        self.assertIn('"${WEB_BIND:-127.0.0.1}:${WEB_PORT:-8000}:8000"', self.service("compose.yaml", "web"))
        self.assertIn('"127.0.0.1:${DB_PORT:-5432}:5432"', self.service("compose.yaml", "db"))

    def test_dev_web_and_db_share_credentials(self):
        web, db = (self.service("compose.yaml", s) for s in ("web", "db"))
        for name in ("POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD"):
            setting = re.search(rf"{name}: \${{{name}:-\w+}}", db)
            self.assertIsNotNone(setting, name)
            self.assertIn(setting.group(), web)

    def test_prod_drops_dev_settings(self):
        web, db = (self.service("compose.prod.yaml", s) for s in ("web", "db"))
        for reset in ("command: !reset", "ports: !reset", "volumes: !reset", "environment: !override"):
            self.assertIn(reset, web)
        for reset in ("ports: !reset", "environment: !override"):
            self.assertIn(reset, db)

    def test_prod_requires_a_database_host(self):
        self.assertIn("${POSTGRES_HOST:?", self.service("compose.prod.yaml", "web"))
