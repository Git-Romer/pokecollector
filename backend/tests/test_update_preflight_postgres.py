"""Opt-in integration checks; point ONLY at a disposable PostgreSQL instance."""
import contextlib
import io
import os
import secrets
import unittest
from unittest.mock import patch

from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from services import update_preflight, startup_checks
from services.auth_policy import load_auth_policy


@unittest.skipUnless(os.environ.get('POKECOLLECTOR_PREFLIGHT_TEST_DATABASE_URL'), 'disposable PostgreSQL required')
class PostgreSQLPreflightTests(unittest.TestCase):
    def setUp(self):
        self.url = os.environ['POKECOLLECTOR_PREFLIGHT_TEST_DATABASE_URL']
        self.engine = create_engine(self.url)
        with self.engine.begin() as conn:
            conn.execute(text('CREATE TABLE IF NOT EXISTS update_guard_sentinel (id integer primary key)'))
            conn.execute(text('INSERT INTO update_guard_sentinel VALUES (1) ON CONFLICT DO NOTHING'))

    def tearDown(self):
        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(text('SELECT count(*) FROM update_guard_sentinel')).scalar_one(), 1)
        self.engine.dispose()

    def check(self, url):
        output = io.StringIO()
        with patch.dict(os.environ, {'DATABASE_URL': url, 'AUTH_MODE': 'local', 'USER_MODE': 'multi'}), contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = update_preflight.main()
        return code, output.getvalue()

    def test_correct_password_passes_without_changing_data(self):
        self.assertEqual(self.check(self.url)[0], 0)

    def test_mismatch_blocks_then_matching_rotated_password_passes(self):
        rotated = secrets.token_urlsafe(32)
        changed_url = self.engine.url.set(password=rotated).render_as_string(hide_password=False)
        self.assertNotEqual(self.check(changed_url)[0], 0)
        # Synthetic role only. Never invoke against an existing installation.
        with self.engine.connect().execution_options(isolation_level='AUTOCOMMIT') as conn:
            conn.execute(text('ALTER ROLE pokemon PASSWORD :password'), {'password': rotated})
        try:
            self.assertNotEqual(self.check(self.url)[0], 0)
            self.assertEqual(self.check(changed_url)[0], 0)
        finally:
            replacement = create_engine(changed_url)
            try:
                with replacement.connect().execution_options(isolation_level='AUTOCOMMIT') as conn:
                    conn.execute(text('ALTER ROLE pokemon PASSWORD :password'), {'password': self.engine.url.password})
            finally:
                replacement.dispose()

    def test_role_default_read_only_is_detected_before_forced_read_only_probe(self):
        with self.engine.connect().execution_options(isolation_level='AUTOCOMMIT') as conn:
            conn.execute(text('ALTER ROLE pokemon SET default_transaction_read_only TO on'))
            try:
                code, output = self.check(self.url)
                self.assertNotEqual(code, 0)
                self.assertIn('read-only', output)
            finally:
                conn.execute(text('ALTER ROLE pokemon RESET default_transaction_read_only'))

    def test_non_superuser_schema_permissions_and_core_owner_diagnostics(self):
        # All roles/tables exist only in this test's disposable PostgreSQL instance.
        password = secrets.token_urlsafe(32)
        with self.engine.begin() as conn:
            conn.execute(text('CREATE ROLE startup_limited LOGIN PASSWORD :password'), {'password': password})
            conn.execute(text('GRANT USAGE ON SCHEMA public TO startup_limited'))
        limited = self.engine.url.set(username='startup_limited', password=password).render_as_string(hide_password=False)
        try:
            code, output = self.check(limited)
            self.assertNotEqual(code, 0)
            self.assertIn('schema', output)
            with self.engine.begin() as conn:
                conn.execute(text('GRANT CREATE ON SCHEMA public TO startup_limited'))
            self.assertEqual(self.check(limited)[0], 0)
            with self.engine.begin() as conn:
                conn.execute(text('CREATE TABLE settings (key text primary key, value text)'))
            code, output = self.check(limited)
            self.assertNotEqual(code, 0)
            self.assertIn('owner', output)
        finally:
            with self.engine.begin() as conn:
                conn.execute(text('DROP TABLE IF EXISTS settings'))
                conn.execute(text('DROP OWNED BY startup_limited'))
                conn.execute(text('DROP ROLE startup_limited'))

    def test_required_backup_uses_installed_dump_client_without_creating_backup(self):
        from services import pre_upgrade_backup as backup
        with self.engine.begin() as conn:
            conn.execute(text('CREATE TABLE settings (key text primary key, value text)'))
            conn.execute(text("INSERT INTO settings VALUES ('last_successful_app_version', '1.66.2')"))
        try:
            with patch.dict(os.environ, {'PRE_UPGRADE_BACKUP_ENABLED': 'true', 'PRE_UPGRADE_BACKUP_REQUIRED': 'true'}), patch.object(backup, '_create_pg_dump') as dump, patch.object(startup_checks, 'check_required_directory') as directory:
                self.assertEqual(self.check(self.url)[0], 0)
                dump.assert_not_called()
                directory.assert_not_called()
            with patch.dict(os.environ, {'PRE_UPGRADE_BACKUP_ENABLED': 'true', 'PRE_UPGRADE_BACKUP_REQUIRED': 'true'}), patch.object(startup_checks, 'check_backup_tooling', side_effect=startup_checks.StartupCheckError('Required backup client unavailable')):
                code, output = self.check(self.url)
                self.assertNotEqual(code, 0)
                self.assertIn('backup client', output)
            with self.engine.connect() as conn:
                self.assertEqual(conn.execute(text('SELECT count(*) FROM settings')).scalar_one(), 1)
        finally:
            with self.engine.begin() as conn:
                conn.execute(text('DROP TABLE settings'))

    def test_oidc_only_check_reads_real_schema_and_identity_without_mutating(self):
        from services.auth_policy import AuthPolicy, OidcConfig
        policy = AuthPolicy('oidc-only', OidcConfig('https://identity.example', 'synthetic-client', 'synthetic-secret', 'https://app.example/api/auth/oidc/callback', 'Test'))
        with self.engine.begin() as conn:
            conn.execute(text('CREATE TABLE users (id integer primary key, role text, is_active boolean)'))
            conn.execute(text('CREATE TABLE oidc_identities (user_id integer, issuer text)'))
        try:
            with self.assertRaises(startup_checks.StartupCheckError):
                startup_checks.check_database(self.url, policy, '1.66.3')
            with self.engine.begin() as conn:
                conn.execute(text("INSERT INTO users VALUES (1, 'admin', true)"))
                conn.execute(text("INSERT INTO oidc_identities VALUES (1, 'https://identity.example')"))
            startup_checks.check_database(self.url, policy, '1.66.3')
            with self.engine.connect() as conn:
                self.assertEqual(conn.execute(text('SELECT count(*) FROM oidc_identities')).scalar_one(), 1)
        finally:
            with self.engine.begin() as conn:
                conn.execute(text('DROP TABLE oidc_identities'))
                conn.execute(text('DROP TABLE users'))

    def test_preflight_connection_is_server_enforced_read_only(self):
        def inspect_engine(*args, **kwargs):
            engine = create_engine(*args, **kwargs)
            with engine.connect() as conn:
                if 'default_transaction_read_only=on' in kwargs['connect_args']['options']:
                    self.assertEqual(conn.execute(text('SHOW transaction_read_only')).scalar_one(), 'on')
                    with self.assertRaises(DBAPIError):
                        conn.execute(text('INSERT INTO update_guard_sentinel VALUES (2)'))
            return engine
        with patch.object(startup_checks, 'create_engine', side_effect=inspect_engine):
            startup_checks.check_database(self.url, load_auth_policy(), '1.66.3')
