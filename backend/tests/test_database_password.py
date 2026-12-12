"""Credential configuration checks without connections or production secrets."""
import asyncio
import unittest
from unittest.mock import patch

from services.database_password import DatabasePasswordError, validate_database_password


class DatabasePasswordTests(unittest.TestCase):
    def test_bundled_password_is_rejected_even_when_encoded(self):
        for password in ('changeme', '%63hangeme'):
            with self.subTest(password=password), self.assertRaises(DatabasePasswordError):
                validate_database_password(f'postgresql://test:{password}@example.test/test')

    def test_explicit_empty_password_is_rejected(self):
        with self.assertRaises(DatabasePasswordError):
            validate_database_password('postgresql://test:@example.test/test')

    def test_absent_url_password_preserves_external_credential_sources(self):
        validate_database_password('postgresql://test@example.test/test')
        validate_database_password('postgresql://test@example.test/test?service=collection')

    def test_password_query_parameter_cannot_hide_default(self):
        with self.assertRaises(DatabasePasswordError):
            validate_database_password('postgresql://test@example.test/test?password=changeme')

    def test_configured_password_and_literal_percent_text_are_accepted(self):
        for password in ('unique-test-value', '%2563hangeme'):
            validate_database_password(f'postgresql://test:{password}@example.test/test')

    def test_sqlite_has_no_server_password_requirement(self):
        validate_database_password('sqlite:///:memory:')

    def test_parse_errors_do_not_echo_secret_material(self):
        for url in ('not a url synthetic-private-value', 'postgresql://test:synthetic-private-value@example.test:bad/test'):
            with self.assertRaises(DatabasePasswordError) as caught:
                validate_database_password(url)
            self.assertNotIn('synthetic-private-value', str(caught.exception))
            self.assertTrue(caught.exception.__suppress_context__)

    def test_startup_refuses_before_backups_or_migrations(self):
        import main
        async def start():
            async with main.lifespan(main.app):
                self.fail('Insecure startup must not reach readiness')
        with (
            patch('database.DATABASE_URL', 'postgresql://test:changeme@example.test/test'),
            patch('database.init_db') as initialize,
            patch('services.pre_upgrade_backup.maybe_create_pre_upgrade_backup') as backup,
        ):
            with self.assertRaises(DatabasePasswordError):
                asyncio.run(start())
        initialize.assert_not_called()
        backup.assert_not_called()
