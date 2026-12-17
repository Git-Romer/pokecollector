"""Shared sync interval validation.

New writes accept the Settings dropdown cadences and the existing 30-minute
price default. Stored schedules use a separate compatibility policy so valid
custom cadences survive upgrades without increasing provider traffic.
"""

import datetime

FULL_SYNC_INTERVAL_DAYS = frozenset({1, 2, 3, 5, 7, 14, 30})
PRICE_SYNC_INTERVAL_MINUTES = frozenset({30, 60, 120, 180, 360, 720, 1440})

DEFAULT_FULL_SYNC_INTERVAL_DAYS = 5
DEFAULT_PRICE_SYNC_INTERVAL_MINUTES = 30


def _coerce_int(value) -> int | None:
    """Return a whole number, or None when the value is not one."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else None
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return None
    return None


def parse_stored_sync_interval(value, *, unit: str, minimum: int) -> int:
    """Preserve existing custom cadences that can form a future datetime.

    This is deliberately separate from the selectable write policy: upgrades
    must not turn a slower custom schedule into the faster default.
    """
    interval = _coerce_int(value)
    if interval is None or interval < minimum:
        raise ValueError("stored interval is below the safe minimum or not whole")
    try:
        datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(**{unit: interval})
    except (OverflowError, TypeError) as exc:
        raise ValueError("stored interval exceeds the supported datetime range") from exc
    return interval


def parse_full_sync_interval_days(value) -> int:
    """Return a validated full-sync interval in days.

    Raises ``ValueError`` when the value is not one of the allowed cadences.
    """
    days = _coerce_int(value)
    if days not in FULL_SYNC_INTERVAL_DAYS:
        allowed = ", ".join(str(item) for item in sorted(FULL_SYNC_INTERVAL_DAYS))
        raise ValueError(f"full sync interval must be one of {allowed} days")
    return days


def price_sync_interval_options() -> str:
    """Return the allowed price-sync intervals as a comma-separated string."""
    return ", ".join(str(item) for item in sorted(PRICE_SYNC_INTERVAL_MINUTES))


def parse_price_sync_interval_minutes(value) -> int:
    """Return a validated price-sync interval in minutes.

    Raises ``ValueError`` when the value is not one of the allowed cadences.
    """
    minutes = _coerce_int(value)
    if minutes not in PRICE_SYNC_INTERVAL_MINUTES:
        raise ValueError(
            "price sync interval must be one of "
            f"{price_sync_interval_options()} minutes"
        )
    return minutes
