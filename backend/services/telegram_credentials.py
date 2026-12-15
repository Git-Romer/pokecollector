"""Resolve Telegram credentials from per-user overrides and the environment.

The old startup migration copied environment credentials into the admin's
``UserSetting`` rows. Those rows are indistinguishable from a value the admin
saved in Settings. Preserve all non-empty stored values, including legacy rows,
until explicitly cleared in Settings. New environment credentials are resolved
at runtime rather than copied into the database.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

TOKEN_KEY = "telegram_bot_token"
CHAT_ID_KEY = "telegram_chat_id"
USER_ORIGIN = "user"
ENVIRONMENT_ORIGIN = "environment"


def origin_key(key: str) -> str:
    return f"{key}_origin"


INTERNAL_SETTING_KEYS = {origin_key(TOKEN_KEY), origin_key(CHAT_ID_KEY)}


@dataclass(frozen=True)
class TelegramCredentials:
    token: str = ""
    chat_id: str = ""
    token_source: str | None = None
    chat_id_source: str | None = None


def record_user_origin(db, user_id: int, key: str, value: str) -> None:
    """Mark a stored Telegram value as an explicit user override.

    An empty value clears the marker so the environment can apply again.
    """
    if key not in (TOKEN_KEY, CHAT_ID_KEY):
        return

    from models import UserSetting

    marker_key = origin_key(key)
    row = db.query(UserSetting).filter(
        UserSetting.user_id == user_id,
        UserSetting.key == marker_key,
    ).first()
    if value:
        if row:
            row.value = USER_ORIGIN
        else:
            db.add(UserSetting(user_id=user_id, key=marker_key, value=USER_ORIGIN))
    elif row:
        db.delete(row)


def _resolve_value(stored: str, origin: str, environment: str) -> tuple[str, str | None]:
    if stored:
        # Legacy rows can be startup copies or deliberate personal settings.
        # Preserve both until the administrator explicitly clears the override.
        return stored, USER_ORIGIN
    if environment:
        return environment, ENVIRONMENT_ORIGIN
    return "", None


def resolve_telegram_credentials(db, user_id: int | None) -> TelegramCredentials:
    """Return the effective credentials and where each value came from.

    Environment fallback is limited to administrators, matching the settings
    endpoint: a trainer without their own credentials must not send through the
    server administrator's bot.
    """
    if db is None or user_id is None:
        return TelegramCredentials()

    from models import User, UserSetting

    rows = db.query(UserSetting).filter(
        UserSetting.user_id == user_id,
        UserSetting.key.in_(
            (
                TOKEN_KEY,
                CHAT_ID_KEY,
                origin_key(TOKEN_KEY),
                origin_key(CHAT_ID_KEY),
            )
        ),
    ).all()
    values = {row.key: row.value for row in rows}
    stored_token = values.get(TOKEN_KEY, "") or ""
    stored_chat_id = values.get(CHAT_ID_KEY, "") or ""

    user = db.query(User).filter(User.id == user_id).first()
    is_admin = user is not None and user.role == "admin"
    environment_token = os.environ.get("TELEGRAM_BOT_TOKEN", "") if is_admin else ""
    environment_chat_id = os.environ.get("TELEGRAM_CHAT_ID", "") if is_admin else ""

    token, token_source = _resolve_value(
        stored_token,
        values.get(origin_key(TOKEN_KEY), "") or "",
        environment_token,
    )
    chat_id, chat_id_source = _resolve_value(
        stored_chat_id,
        values.get(origin_key(CHAT_ID_KEY), "") or "",
        environment_chat_id,
    )
    return TelegramCredentials(token, chat_id, token_source, chat_id_source)
