import os
import tempfile
from io import StringIO
from pathlib import Path
from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, override_settings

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
