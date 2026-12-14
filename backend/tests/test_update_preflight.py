import contextlib
import io
import unittest
from unittest.mock import patch

from services.update_preflight import main


class UpdatePreflightTests(unittest.TestCase):
    def run_check(self, env, **kwargs):
        output = io.StringIO()
        with patch.dict('os.environ', env, clear=True), contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = main(**kwargs)
        return code, output.getvalue()

    def test_default_password_blocks_before_connection(self):
        with patch('services.startup_checks.check_database') as check:
            code, output = self.run_check({'DATABASE_URL': 'postgresql://pokemon:changeme@db/pokemon'})
        self.assertNotEqual(code, 0)
        check.assert_not_called()
        self.assertIn('BLOCKED', output)
        self.assertIn('DEPLOYMENT.md', output)

    def test_success_reports_read_only_check(self):
        with patch('services.startup_checks.check_database') as check:
            code, output = self.run_check({'DATABASE_URL': 'postgresql://pokemon:synthetic-test@db/pokemon'})
        self.assertEqual(code, 0)
        check.assert_called_once()
        self.assertIn('PASSED', output)

    def test_connection_errors_do_not_disclose_secrets(self):
        secret = 'synthetic-do-not-log'
        with patch('services.startup_checks.create_engine', side_effect=RuntimeError(secret)):
            code, output = self.run_check({'DATABASE_URL': f'postgresql://pokemon:{secret}@db/pokemon'})
        self.assertNotEqual(code, 0)
        self.assertNotIn(secret, output)
        self.assertIn('database', output.lower())

    def test_missing_database_url_is_not_silently_defaulted(self):
        code, output = self.run_check({})
        self.assertNotEqual(code, 0)
        self.assertIn('DATABASE_URL', output)

    def test_startup_uses_shared_guard_before_backup_or_migration(self):
        import asyncio
        import main as app_main
        async def start():
            async with app_main.lifespan(app_main.app):
                self.fail('blocked startup reached readiness')
        with (
            patch('services.startup_checks.validate_update_prerequisites', side_effect=RuntimeError('synthetic future prerequisite')),
            patch('database.init_db') as initialize,
            patch('services.pre_upgrade_backup.maybe_create_pre_upgrade_backup') as backup,
        ):
            with self.assertRaisesRegex(RuntimeError, 'synthetic future prerequisite'):
                asyncio.run(start())
        initialize.assert_not_called()
        backup.assert_not_called()

    def test_invalid_authentication_configuration_blocks(self):
        with patch('services.startup_checks.check_database') as check:
            code, output = self.run_check({'DATABASE_URL': 'postgresql://pokemon:synthetic-test@db/pokemon', 'AUTH_MODE': 'invalid'})
        self.assertNotEqual(code, 0)
        check.assert_not_called()
        self.assertIn('authentication', output.lower())
