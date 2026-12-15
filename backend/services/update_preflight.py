"""Compose command adapter for the canonical cumulative startup guard."""
import os
import sys

from services.database_password import DatabasePasswordError
from services.startup_checks import StartupCheckError, validate_update_prerequisites


def main():
    url = os.getenv('DATABASE_URL', '')
    if not url:
        print('UPDATE BLOCKED: DATABASE_URL must be configured. See docs/DEPLOYMENT.md#compose-startup-guard.', file=sys.stderr)
        return 1
    try:
        validate_update_prerequisites(url)
    except (DatabasePasswordError, StartupCheckError) as exc:
        print(f'UPDATE BLOCKED: {exc} See docs/DEPLOYMENT.md#compose-startup-guard.', file=sys.stderr)
        return 1
    print('UPDATE CHECK PASSED: read-only startup prerequisites passed. Runtime folder checks and the actual required backup still run in the backend before migrations. This is not a guarantee of migration success.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
