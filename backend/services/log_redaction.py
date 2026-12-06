"""Redact bot tokens from log records before any handler formats them.

Telegram's Bot API carries the token in the request URL path
(``https://api.telegram.org/bot<token>/sendMessage``). ``httpx`` logs every
request URL at INFO, and a failed send also reports the exception, so without a
redaction boundary the bot token ends up in container logs and in the
downloadable debug log (``GET /api/settings/debug-log``).

Filters mutate the record before a handler formats it. They are installed on the
handlers that actually emit (root/stdout/debug file) as well as on the loggers
that produce the URL, so a handler added later can be covered by installing the
filter on it too (:func:`install_telegram_log_redaction` is idempotent).
"""

from __future__ import annotations

import logging
import re

REDACTED = "<redacted>"

# The Bot API token is `<bot_id>:<secret>`; accept the character set Telegram
# uses so a token embedded anywhere in a message is replaced, not just the
# canonical POST line.
_TELEGRAM_BOT_URL = re.compile(
    r"(?i)(api\.telegram\.org/bot)[A-Za-z0-9:_\-]+"
)


def redact_telegram_tokens(value: str) -> str:
    """Return ``value`` with any Telegram bot token in a Bot API URL removed."""
    if not isinstance(value, str) or not value:
        return value
    return _TELEGRAM_BOT_URL.sub(r"\1" + REDACTED, value)


def _redact_value(value):
    """Redact a string argument or a URL-like object rendered into a message.

    httpx passes ``request.url`` as an ``httpx.URL`` object, not a string, so a
    filter that only handled ``str`` arguments left the Bot API URL (and token)
    untouched at the exact producer that logs it.
    """
    if isinstance(value, str):
        return redact_telegram_tokens(value)
    try:
        rendered = str(value)
    except Exception:
        return value
    if _TELEGRAM_BOT_URL.search(rendered):
        return redact_telegram_tokens(rendered)
    return value


class TelegramTokenRedactionFilter(logging.Filter):
    """Redact Telegram bot tokens from a log record's message and arguments."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            if isinstance(record.msg, str):
                record.msg = redact_telegram_tokens(record.msg)
            else:
                record.msg = _redact_value(record.msg)
            args = record.args
            if isinstance(args, tuple):
                record.args = tuple(_redact_value(item) for item in args)
            elif isinstance(args, dict):
                record.args = {
                    key: _redact_value(item) for key, item in args.items()
                }
        except Exception:  # pragma: no cover - logging must never break a request
            return True
        return True


def ensure_filter(target) -> None:
    """Attach the redaction filter unless the target already carries one."""
    if not any(
        isinstance(existing, TelegramTokenRedactionFilter)
        for existing in target.filters
    ):
        target.addFilter(TelegramTokenRedactionFilter())


def install_telegram_log_redaction() -> None:
    """Install the redaction filter on the loggers and handlers that emit."""
    # httpx logs the request line (URL included) itself. The application module
    # is covered separately so a future non-httpx transport cannot reintroduce
    # the leak through its own exception text.
    for name in ("httpx", "services.telegram"):
        ensure_filter(logging.getLogger(name))
    for handler in logging.getLogger().handlers:
        ensure_filter(handler)
    for name in ("uvicorn", "uvicorn.access", "uvicorn.error"):
        for handler in logging.getLogger(name).handlers:
            ensure_filter(handler)
