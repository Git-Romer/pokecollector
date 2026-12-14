"""Cumulative, read-only startup prerequisites.

This module must not import main, database, auth or schedulers: those imports can
initialize runtime state. Both Compose preflight and backend startup call here.
Domain helpers (credential parsing, auth policy, backup planning) stay canonical.
"""
import logging
import os
import re
import shutil
import subprocess
from pathlib import Path

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.pool import NullPool

from services.auth_policy import AuthConfigError, AUTH_MODE_OIDC_ONLY, validate_startup_auth_config
from services.database_password import parse_database_url, validate_database_password
from services.app_version import read_app_version

logger = logging.getLogger(__name__)


class StartupCheckError(RuntimeError):
    """Actionable failure whose message contains no credentials."""


OIDC_ADMIN_HELP = (
    'AUTH_MODE=oidc-only requires an active administrator linked to the '
    'configured OIDC issuer before startup can complete. Start with '
    'AUTH_MODE=mixed, sign in as a local administrator, link that account, '
    'then switch to oidc-only.'
)


def check_oidc_administrator(connection, policy):
    if policy.auth_mode != AUTH_MODE_OIDC_ONLY or policy.oidc is None:
        return
    inspector = inspect(connection)
    required = {'users': {'id', 'role', 'is_active'}, 'oidc_identities': {'user_id', 'issuer'}}
    for table, columns in required.items():
        if not inspector.has_table(table) or not columns.issubset({c['name'] for c in inspector.get_columns(table)}):
            raise StartupCheckError(OIDC_ADMIN_HELP)
    linked = connection.execute(text('''
        SELECT EXISTS (
            SELECT 1 FROM users u JOIN oidc_identities i ON i.user_id = u.id
            WHERE u.role = 'admin' AND u.is_active = true AND i.issuer = :issuer
        )
    '''), {'issuer': policy.oidc.issuer_url}).scalar_one()
    if not linked:
        raise StartupCheckError(OIDC_ADMIN_HELP)


def check_backup_tooling(server_major):
    binary = shutil.which('pg_dump')
    if not binary:
        raise StartupCheckError('Required upgrade backup cannot run: pg_dump is missing from the backend image.')
    try:
        result = subprocess.run([binary, '--version'], capture_output=True, text=True, timeout=5)
        match = re.search(r'\b(\d+)(?:\.\d+)+', result.stdout)
        if result.returncode or not match or int(match[1]) < server_major:
            raise ValueError('incompatible client')
    except (OSError, ValueError, subprocess.SubprocessError):
        raise StartupCheckError('Required upgrade backup needs pg_dump with a major version at least as new as the PostgreSQL server. Use the supported backend image.') from None


def check_required_directory(path):
    """Check actual backend mount metadata without creating a test file.

    This cannot prove a later write will succeed; actual backup success remains
    mandatory. Checking the preflight container's empty filesystem is not valid.
    """
    path = Path(path)
    if path.exists() and not path.is_dir():
        raise StartupCheckError('Required BACKUP_DIR is not a directory. Check the backend backup mount.')
    parent = path
    while not parent.exists() and parent != parent.parent:
        parent = parent.parent
    if not parent.is_dir() or not os.access(parent, os.W_OK | os.X_OK, effective_ids=True):
        raise StartupCheckError('Required BACKUP_DIR is not writable by the backend user. Fix the backup mount permissions before updating.')


def check_backup_readiness(connection, current_version, *, runtime):
    from services import pre_upgrade_backup as backup
    plan = backup.inspect_upgrade_backup(connection, current_version)
    if not plan.needed:
        return
    server_major = int(connection.execute(text("SHOW server_version_num")).scalar_one()) // 10000
    try:
        check_backup_tooling(server_major)
        if runtime and not backup._backup_already_exists(current_version, plan.previous_version):
            check_required_directory(backup.BACKUP_DIR)
    except (StartupCheckError, OSError) as exc:
        error = exc if isinstance(exc, StartupCheckError) else StartupCheckError('Required backup filesystem could not be inspected. Check BACKUP_DIR and the backend mount permissions.')
        if backup._env_bool('PRE_UPGRADE_BACKUP_REQUIRED', True):
            raise error from None
        logger.warning('Optional upgrade backup readiness: %s', error)
    # Warnings never change the backup's existing enabled/required policy.


def check_database_suitability(connection):
    if connection.execute(text('SELECT pg_is_in_recovery()')).scalar_one():
        raise StartupCheckError('PostgreSQL is a standby/recovery server. Point DATABASE_URL at the writable primary before starting migrations.')
    allowed = connection.execute(text("SELECT has_schema_privilege(current_schema(), 'USAGE') AND has_schema_privilege(current_schema(), 'CREATE')")).scalar_one()
    if not allowed:
        raise StartupCheckError('Database role needs USAGE and CREATE on the application migration schema. A PostgreSQL superuser is not required.')
    # Check only core app tables, never unrelated tables in a shared database.
    # This is an early diagnostic, not proof that every future DDL will succeed.
    inaccessible = connection.execute(text('''
        SELECT EXISTS (
            SELECT 1 FROM pg_class c
            WHERE pg_table_is_visible(c.oid) AND c.relkind IN ('r', 'p')
            AND c.relname IN ('users', 'settings', 'cards', 'collection', 'binders')
            AND NOT pg_has_role(c.relowner, 'USAGE')
        )
    ''')).scalar_one()
    if inaccessible:
        raise StartupCheckError('Database role cannot alter existing core application tables. Use the application owner role or an inherited owner role; do not grant blanket superuser access.')


def warn_runtime_paths():
    if not (os.getenv('JWT_SECRET_KEY') or '').strip():
        path = Path(os.getenv('JWT_SECRET_FILE') or str(Path(os.getenv('DATA_DIR', '/app/data')) / 'auth/jwt_secret.key'))
        parent = path.parent
        while not parent.exists() and parent != parent.parent:
            parent = parent.parent
        unavailable = (not path.is_file() or not os.access(path, os.R_OK, effective_ids=True)) if path.exists() else not os.access(parent, os.W_OK | os.X_OK, effective_ids=True)
        if unavailable:
            logger.warning('Session signing-key persistence may be unavailable. The existing ephemeral-key fallback remains; sessions may reset on restart. Check the auth-data mount or configured JWT_SECRET_KEY.')
    root = Path(os.getenv('DATA_DIR', '/app/data'))
    while not root.exists() and root != root.parent:
        root = root.parent
    try:
        if shutil.disk_usage(root).free < 64 * 1024 * 1024:
            logger.warning('Low free space on the backend data filesystem (under 64 MiB warning threshold). This does not measure all host/database storage.')
    except OSError:
        logger.warning('Could not inspect backend data-filesystem capacity; check storage before updating.')


def warn_downgrade(connection, current_version):
    from services.pre_upgrade_backup import _settings_table_exists, _read_setting, LAST_VERSION_SETTING
    if not _settings_table_exists(connection):
        return
    previous = _read_setting(connection, LAST_VERSION_SETTING)
    if previous and re.fullmatch(r'\d+\.\d+\.\d+', previous) and re.fullmatch(r'\d+\.\d+\.\d+', current_version):
        if tuple(map(int, previous.split('.'))) > tuple(map(int, current_version.split('.'))):
            logger.warning('Target app version is older than the last successful database app version. Review schema compatibility and rollback guidance; image rollback is not a database restore.')


def check_writable_target(url):
    # Inspect the real migration connection's default before overriding it for
    # the catalogue checks. SHOW is read-only; never trial-write to prove access.
    options = str(url.query.get('options', os.getenv('PGOPTIONS', ''))) + ' -c statement_timeout=10000'
    probe = create_engine(url, poolclass=NullPool, connect_args={'connect_timeout': 10, 'options': options})
    try:
        with probe.connect() as connection:
            if connection.execute(text('SHOW transaction_read_only')).scalar_one() == 'on':
                raise StartupCheckError('The configured database connection is read-only. Point DATABASE_URL at a writable primary and review role/database connection settings before migrations.')
    finally:
        probe.dispose()


def check_database(database_url, policy, current_version, *, runtime=False):
    url = parse_database_url(database_url)
    options = str(url.query.get('options', os.getenv('PGOPTIONS', ''))) + ' -c default_transaction_read_only=on -c statement_timeout=10000'
    engine = None
    try:
        check_writable_target(url)
        engine = create_engine(url, poolclass=NullPool, connect_args={'connect_timeout': 10, 'options': options})
        with engine.connect() as connection:
            connection.execute(text('SELECT 1')).scalar_one()
            check_database_suitability(connection)
            check_oidc_administrator(connection, policy)
            check_backup_readiness(connection, current_version, runtime=runtime)
            warn_downgrade(connection, current_version)
    except StartupCheckError:
        raise
    except Exception:
        raise StartupCheckError('Database prerequisite inspection failed. Check DATABASE_URL, the stored role password, connection settings and catalogue-reading permissions. No migrations were run; driver details are suppressed to protect credentials.') from None
    finally:
        if engine is not None:
            engine.dispose()


def validate_update_prerequisites(database_url, *, current_version=None, runtime=False, user_mode=None):
    """The single cumulative entry point, before backup/migrations on every boot."""
    validate_database_password(database_url)
    try:
        policy = validate_startup_auth_config(user_mode=user_mode if user_mode is not None else (os.getenv('USER_MODE', '').strip().lower() or None))
    except AuthConfigError as exc:
        raise StartupCheckError(f'Invalid authentication configuration: {exc}') from None
    if parse_database_url(database_url).get_backend_name() != 'sqlite':
        check_database(database_url, policy, current_version or read_app_version(), runtime=runtime)
    if runtime:
        try:
            warn_runtime_paths()
        except OSError:
            logger.warning('Could not inspect backend runtime paths. Check the auth-data mount and available storage; existing fallback behavior is unchanged.')
    return policy
