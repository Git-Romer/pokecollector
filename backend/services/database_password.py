"""Reject known-insecure configured credentials, without guessing libpq secrets.

Based on lamiskin's startup-password hardening proposal (#496). Passwordless
URLs are valid for externally supplied credentials, sockets and managed auth;
this configuration check does not prove that the database enforces a password.
"""
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


class DatabasePasswordError(RuntimeError):
    """An invalid URL or explicitly insecure database credential."""


def parse_database_url(database_url: str):
    try:
        return make_url(database_url)
    except (ArgumentError, ValueError, TypeError):
        # Parser messages can contain the raw URL, so never chain them.
        raise DatabasePasswordError(
            'DATABASE_URL could not be parsed; see docs/DEPLOYMENT.md#database-password.'
        ) from None


def validate_database_password(database_url: str) -> None:
    url = parse_database_url(database_url)
    if url.get_backend_name() == 'sqlite':
        return
    passwords = []
    if url.password is not None:
        passwords.append(url.password)
    query_password = url.query.get('password')
    if query_password is not None:
        passwords.extend(query_password if isinstance(query_password, tuple) else [query_password])
    if any(password in ('', 'changeme') for password in passwords):
        raise DatabasePasswordError(
            'Refusing an empty or bundled default database password. For an existing '
            'database, changing POSTGRES_PASSWORD alone does not rotate the stored '
            'role password. See docs/DEPLOYMENT.md#database-password for safe rotation '
            'and recovery. No database changes have been made by this check.'
        )
