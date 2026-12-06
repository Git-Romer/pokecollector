"""Reject the default or an empty database password at startup.

PostgreSQL keeps the password chosen when its data directory was first
initialised, so an installation that still relies on the Compose default has a
database that anyone who can reach it can open. The backend refuses to start in
that state; there is deliberately no override switch.
"""

import logging

from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

logger = logging.getLogger(__name__)

DEFAULT_DATABASE_URL = "postgresql://pokemon:changeme@localhost:5432/pokemon_tcg"
DEFAULT_DATABASE_PASSWORD = "changeme"

_INSECURE_PASSWORD_BANNER = """
================================================================================
ERROR: refusing to start with an insecure database password
================================================================================
The backend database password in DATABASE_URL is missing, empty or still the
default "changeme". That leaves the collection readable and writable by anyone
who can reach PostgreSQL.

There is no override switch. Fix the password now.

An existing installation cannot fix this by editing .env alone: PostgreSQL
applies POSTGRES_PASSWORD only when its data directory is first created.
Rotate the password inside the running database first:

  1. Generate a strong, unique password and keep it secret.
  2. Rotate it in PostgreSQL:
     docker compose exec postgres psql -U pokemon -d pokemon_tcg \\
       -c "ALTER USER pokemon WITH PASSWORD '<new-password>'"
  3. Set POSTGRES_PASSWORD=<new-password> in .env.
  4. Recreate the services with: docker compose up -d
  5. Confirm http://localhost:8000/api/health reports that the backend is up.

A brand-new installation only needs steps 1, 3 and 4: the password is applied
when PostgreSQL first initialises its data directory.

See docs/DEPLOYMENT.md ("Database password") for the full procedure.
================================================================================"""


class DatabasePasswordError(RuntimeError):
    """Raised when DATABASE_URL is unusable or has an insecure password."""


def parse_database_url(database_url: str):
    """Parse DATABASE_URL without echoing it (and its password) on failure."""
    try:
        return make_url(database_url)
    except (ArgumentError, ValueError):
        # SQLAlchemy's parse errors can quote the raw URL, including the
        # password. Suppress the chained exception so startup logs never echo
        # credentials.
        raise DatabasePasswordError(
            "DATABASE_URL could not be parsed. Set POSTGRES_PASSWORD and a valid "
            "DATABASE_URL; see docs/DEPLOYMENT.md."
        ) from None


def validate_database_password(database_url: str) -> None:
    """Refuse a missing, empty or default password for a non-SQLite database.

    ``make_url`` percent-decodes the password exactly once, so the comparison
    below uses its value directly and also catches an encoded form of the
    default.
    """
    url = parse_database_url(database_url)

    if url.get_backend_name() == "sqlite":
        return

    password = url.password or ""
    if password and password != DEFAULT_DATABASE_PASSWORD:
        return

    logger.error(_INSECURE_PASSWORD_BANNER)
    reason = "is empty" if not password else 'is still the default "changeme"'
    raise DatabasePasswordError(
        f"The database password in DATABASE_URL {reason}. Set POSTGRES_PASSWORD "
        "to a strong, unique value; see docs/DEPLOYMENT.md."
    )
