"""The backend must refuse a missing, empty or default database password."""

import asyncio
import unittest
from unittest.mock import patch

from services.database_password import (
    DatabasePasswordError,
    validate_database_password,
)

try:
    import main

    MAIN_AVAILABLE = True
except ModuleNotFoundError:  # pragma: no cover - dependency-guarded test suite
    MAIN_AVAILABLE = False


class DatabasePasswordValidationTests(unittest.TestCase):
    def test_default_password_is_refused(self):
        with self.assertRaises(DatabasePasswordError) as caught:
            validate_database_password(
                "postgresql://pokemon:changeme@postgres:5432/pokemon_tcg"
            )

        self.assertIn("POSTGRES_PASSWORD", str(caught.exception))

    def test_missing_or_empty_password_is_refused(self):
        urls = (
            "postgresql://pokemon:@postgres:5432/pokemon_tcg",
            "postgresql://pokemon@postgres:5432/pokemon_tcg",
        )

        for url in urls:
            with self.subTest(url=url):
                with self.assertRaises(DatabasePasswordError) as caught:
                    validate_database_password(url)
                self.assertIn("is empty", str(caught.exception))

    def test_strong_password_is_accepted(self):
        for url in (
            "postgresql://pokemon:correct-horse-battery-staple@postgres:5432/pokemon_tcg",
            "postgresql+psycopg://pokemon:an-even-stronger-secret@db.example.test:5432/pokemon_tcg",
        ):
            with self.subTest(url=url):
                validate_database_password(url)

    def test_url_encoded_password_is_decoded_before_the_check(self):
        # %63hangeme decodes to the default and must still be refused.
        with self.assertRaises(DatabasePasswordError):
            validate_database_password(
                "postgresql://pokemon:%63hangeme@postgres:5432/pokemon_tcg"
            )

        # An encoded strong password is valid and is not mistaken for the default.
        validate_database_password(
            "postgresql://pokemon:p%40ss%2Fw0rd%21@postgres:5432/pokemon_tcg"
        )

    def test_sqlite_urls_are_not_subject_to_the_password_rule(self):
        validate_database_password("sqlite:///./pokecollector.db")

    def test_refusal_logs_an_actionable_banner(self):
        with self.assertLogs("services.database_password", level="ERROR") as logs:
            with self.assertRaises(DatabasePasswordError):
                validate_database_password(
                    "postgresql://pokemon:changeme@postgres:5432/pokemon_tcg"
                )

        banner = "\n".join(logs.output)
        self.assertIn("refusing to start with an insecure database password", banner)
        self.assertIn("ALTER USER pokemon WITH PASSWORD", banner)
        self.assertIn("docker compose up -d", banner)


@unittest.skipUnless(MAIN_AVAILABLE, "Application module is not available")
class StartupPasswordCheckTests(unittest.TestCase):
    def test_startup_aborts_before_any_database_work(self):
        async def run():
            async with main.lifespan(main.app):
                pass

        with (
            patch(
                "database.DATABASE_URL",
                "postgresql://pokemon:changeme@postgres:5432/pokemon_tcg",
            ),
            patch("database.init_db") as init_db,
            patch("services.pre_upgrade_backup.maybe_create_pre_upgrade_backup") as backup,
        ):
            with self.assertRaises(DatabasePasswordError):
                asyncio.run(run())

        init_db.assert_not_called()
        backup.assert_not_called()


if __name__ == "__main__":
    unittest.main()
