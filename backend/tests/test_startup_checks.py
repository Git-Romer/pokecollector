"""Read-only startup checks; no server or scheduler required."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine, text
from services.auth_policy import AuthPolicy, OidcConfig
from services.startup_checks import StartupCheckError, check_oidc_administrator


def oidc_policy():
    return AuthPolicy('oidc-only', OidcConfig('https://identity.example', 'synthetic-client', 'synthetic-secret', 'https://app.example/api/auth/oidc/callback', 'Test'))


class StartupChecksTests(unittest.TestCase):
    def test_existing_actual_backup_failure_gate_is_preserved(self):
        from services import pre_upgrade_backup as backup
        from unittest.mock import MagicMock
        engine = MagicMock()
        engine.dialect.name = 'postgresql'
        for required in ['true', 'false']:
            with patch.dict(os.environ, {'PRE_UPGRADE_BACKUP_ENABLED': 'true', 'PRE_UPGRADE_BACKUP_REQUIRED': required}), patch.object(backup, 'inspect_upgrade_backup', return_value=backup.UpgradeBackupPlan(True, '1.66.2', '')), patch.object(backup, '_backup_already_exists', return_value=False), patch.object(backup, '_create_pg_dump', side_effect=RuntimeError('synthetic backup failure')) as dump:
                if required == 'true':
                    with self.assertRaises(RuntimeError):
                        backup.maybe_create_pre_upgrade_backup(engine, 'synthetic-url', '1.66.3')
                else:
                    with self.assertLogs(backup.logger, level='WARNING'):
                        self.assertIsNone(backup.maybe_create_pre_upgrade_backup(engine, 'synthetic-url', '1.66.3'))
                dump.assert_called_once()

    def test_post_migration_check_keeps_autoflush_disabled_without_writes(self):
        from services.auth_admin import validate_oidc_only_startup
        from unittest.mock import Mock
        from services import startup_checks as checks
        session = Mock(autoflush=False)
        with patch.object(checks, 'check_oidc_administrator') as check:
            validate_oidc_only_startup(session, oidc_policy())
        session.flush.assert_not_called()
        check.assert_called_once_with(session.connection.return_value, oidc_policy())

    def test_downgrade_warns_without_enforcing_a_new_version_policy(self):
        from services import startup_checks as checks
        from services import pre_upgrade_backup as backup
        from unittest.mock import Mock
        with patch.object(backup, '_settings_table_exists', return_value=True), patch.object(backup, '_read_setting', return_value='1.66.3'), self.assertLogs(checks.logger, level='WARNING'):
            checks.warn_downgrade(Mock(), '1.66.2')

    def test_schema_or_core_ownership_failures_block_without_trial_writes(self):
        from services import startup_checks as checks
        from unittest.mock import Mock
        for answers, message in [([True], 'standby'), ([False, False], 'schema'), ([False, True, True], 'owner')]:
            connection = Mock()
            connection.execute.side_effect = [Mock(scalar_one=Mock(return_value=a)) for a in answers]
            with self.assertRaisesRegex(StartupCheckError, message):
                checks.check_database_suitability(connection)
            self.assertTrue(all(str(call.args[0]).strip().startswith('SELECT') for call in connection.execute.call_args_list))

    def test_backup_client_missing_timeout_or_unparseable_blocks(self):
        from services import startup_checks as checks
        from unittest.mock import Mock
        for result, error in [(Mock(returncode=0, stdout='not a client version'), None), (None, checks.subprocess.TimeoutExpired('pg_dump', 5))]:
            with patch.object(checks.shutil, 'which', return_value='/synthetic/pg_dump'), patch.object(checks.subprocess, 'run', return_value=result, side_effect=error):
                with self.assertRaises(StartupCheckError):
                    checks.check_backup_tooling(18)
        with patch.object(checks.shutil, 'which', return_value=None):
            with self.assertRaises(StartupCheckError):
                checks.check_backup_tooling(18)

    def test_newer_dump_client_is_compatible(self):
        from services import startup_checks as checks
        from unittest.mock import Mock
        with patch.object(checks.shutil, 'which', return_value='/synthetic/pg_dump'), patch.object(checks.subprocess, 'run', return_value=Mock(returncode=0, stdout='pg_dump (PostgreSQL) 19.1')):
            checks.check_backup_tooling(18)

    def test_optional_backup_failure_warns_and_preflight_never_checks_mount(self):
        from services import startup_checks as checks
        from services import pre_upgrade_backup as backup
        from unittest.mock import Mock
        connection = Mock()
        connection.execute.return_value.scalar_one.return_value = '180001'
        with patch.object(backup, 'inspect_upgrade_backup', return_value=backup.UpgradeBackupPlan(True, '1.66.2', '')), patch.dict(os.environ, {'PRE_UPGRADE_BACKUP_REQUIRED': 'false'}), patch.object(checks, 'check_backup_tooling', side_effect=StartupCheckError('client missing')), patch.object(checks, 'check_required_directory') as directory, self.assertLogs(checks.logger, level='WARNING'):
            checks.check_backup_readiness(connection, '1.66.3', runtime=False)
        directory.assert_not_called()

    def test_same_version_does_not_require_backup_tooling(self):
        from services import startup_checks as checks
        from services import pre_upgrade_backup as backup
        from unittest.mock import Mock
        with patch.object(backup, 'inspect_upgrade_backup', return_value=backup.UpgradeBackupPlan(False, '1.66.3', '')), patch.object(checks, 'check_backup_tooling') as tooling:
            checks.check_backup_readiness(Mock(), '1.66.3', runtime=True)
        tooling.assert_not_called()

    def test_runtime_directory_failure_is_required_before_actual_backup(self):
        from services import startup_checks as checks
        from services import pre_upgrade_backup as backup
        from unittest.mock import Mock
        connection = Mock()
        connection.execute.return_value.scalar_one.return_value = '180001'
        with patch.object(backup, 'inspect_upgrade_backup', return_value=backup.UpgradeBackupPlan(True, None, '')), patch.object(backup, '_backup_already_exists', return_value=False), patch.dict(os.environ, {'PRE_UPGRADE_BACKUP_REQUIRED': 'true'}), patch.object(checks, 'check_backup_tooling'), patch.object(checks, 'check_required_directory', side_effect=StartupCheckError('BACKUP_DIR inaccessible')):
            with self.assertRaisesRegex(StartupCheckError, 'BACKUP_DIR'):
                checks.check_backup_readiness(connection, '1.66.3', runtime=True)

    def test_sqlite_development_does_not_create_database(self):
        from services import startup_checks as checks
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / 'not-created.sqlite'
            with patch.dict(os.environ, {}, clear=True):
                checks.validate_update_prerequisites('sqlite:///' + str(database))
            self.assertFalse(database.exists())

    def test_path_capacity_diagnostics_warn_without_writing_or_blocking(self):
        from services import startup_checks as checks
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as directory:
            key = Path(directory) / 'auth' / 'not-created.key'
            with patch.dict(os.environ, {'DATA_DIR': directory, 'JWT_SECRET_FILE': str(key), 'JWT_SECRET_KEY': ''}), patch.object(checks.os, 'access', return_value=False), patch.object(checks.shutil, 'disk_usage', return_value=Mock(free=0)), self.assertLogs(checks.logger, level='WARNING') as logs:
                checks.warn_runtime_paths()
            self.assertFalse(key.exists())
            self.assertEqual(len(logs.output), 2)

    def test_oidc_schema_and_identity_states(self):
        engine = create_engine('sqlite:///:memory:')
        try:
            with engine.begin() as conn:
                conn.execute(text('CREATE TABLE users (id INTEGER, role TEXT, is_active BOOLEAN)'))
                conn.execute(text('CREATE TABLE oidc_identities (user_id INTEGER, issuer TEXT)'))
                conn.execute(text("INSERT INTO users VALUES (1, 'admin', true)"))
                conn.execute(text("INSERT INTO oidc_identities VALUES (1, 'https://other.example')"))
                with self.assertRaises(StartupCheckError):
                    check_oidc_administrator(conn, oidc_policy())
                conn.execute(text("UPDATE oidc_identities SET issuer='https://identity.example'"))
                check_oidc_administrator(conn, oidc_policy())
                conn.execute(text('UPDATE users SET is_active=false'))
                with self.assertRaises(StartupCheckError):
                    check_oidc_administrator(conn, oidc_policy())
        finally:
            engine.dispose()

    def test_backup_client_must_not_be_older_than_server(self):
        from services import startup_checks as checks
        with patch.object(checks.shutil, 'which', return_value='/synthetic/pg_dump'), patch.object(checks.subprocess, 'run') as command:
            command.return_value.returncode = 0
            command.return_value.stdout = 'pg_dump (PostgreSQL) 17.4'
            with self.assertRaisesRegex(StartupCheckError, 'pg_dump'):
                checks.check_backup_tooling(18)

    def test_required_backup_directory_failure_blocks_without_writing(self):
        from services import startup_checks as checks
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'not-created'
            with patch.object(checks.os, 'access', return_value=False):
                with self.assertRaisesRegex(StartupCheckError, 'BACKUP_DIR'):
                    checks.check_required_directory(path)
            self.assertFalse(path.exists())

    def test_backup_plan_respects_fresh_same_version_and_disabled(self):
        from services import pre_upgrade_backup as backup
        from unittest.mock import Mock
        connection = Mock()
        for exists, previous, enabled, expected in [(False, None, 'true', False), (True, '1.66.3', 'true', False), (True, None, 'true', True), (True, '1.66.2', 'false', False), (True, '1.66.2', 'true', True)]:
            with patch.dict(os.environ, {'PRE_UPGRADE_BACKUP_ENABLED': enabled}, clear=True), patch.object(backup, '_settings_table_exists', return_value=exists), patch.object(backup, '_read_setting', return_value=previous):
                self.assertEqual(backup.inspect_upgrade_backup(connection, '1.66.3').needed, expected)

    def test_oidc_only_fresh_database_blocks_without_creating_tables(self):
        engine = create_engine('sqlite:///:memory:')
        try:
            with engine.connect() as conn:
                with self.assertRaisesRegex(StartupCheckError, 'AUTH_MODE=mixed'):
                    check_oidc_administrator(conn, oidc_policy())
                self.assertEqual(conn.execute(text("SELECT count(*) FROM sqlite_master WHERE type='table'")).scalar_one(), 0)
        finally:
            engine.dispose()
