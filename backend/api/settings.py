import logging
import os
import re
from urllib.parse import urlsplit, urlunsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel
from api.auth import get_current_user
from sqlalchemy.orm import Session
from database import get_db
from models import CollectionCardPhoto, Setting, UserSetting, User
from services.debug_logging import configure_debug_logging, get_debug_log_path
from services.digital_sets import DIGITAL_SETS_SETTING_KEY, refresh_digital_catalogue_flags
from services.exchange_rates import (
    CurrencyMetadataUnavailable,
    ExchangeRateError,
    ExchangeRateUnavailable,
    get_currency_metadata,
    get_exchange_rate as get_cached_exchange_rate,
    normalize_currency_pair,
)
from services.card_visibility import get_visible_filter_languages
from services.public_profile_feature import PUBLIC_PROFILES_SETTING_KEY
from services.tcgdex_languages import (
    DEFAULT_TCGDEX_SYNC_LANGUAGES,
    supported_tcgdex_language_payload,
    validate_tcgdex_sync_languages,
)
from services.sync_intervals import (
    parse_full_sync_interval_days,
    parse_price_sync_interval_minutes,
)
from services.scan_trace import (
    SCAN_DIAGNOSTICS_SETTING_KEY,
    delete_user_traces,
    trace_available,
    trace_deletion_available,
)
from services.telegram_credentials import (
    CHAT_ID_KEY,
    INTERNAL_SETTING_KEYS,
    TOKEN_KEY,
    USER_ORIGIN,
    record_user_origin,
    resolve_telegram_credentials,
)

from services.whattrack import (
    WHATTRACK_KEY_HELP_URL,
    WHATTRACK_KEY_SETTING,
    WhatTrackError,
    forget_user as forget_whattrack_user,
    is_plausible_key as is_plausible_whattrack_key,
    verify_key as verify_whattrack_key,
)
from services.scan_providers import (
    ANTHROPIC,
    DEFAULT_OPENAI_BASE_URL,
    GEMINI,
    OPENAI,
    MODEL_PATTERN,
    SCANNER_API_KEY_SETTINGS,
    SCANNER_CUSTOM_MODEL_SETTINGS,
    SCANNER_CAPABILITY_SETTINGS,
    SCANNER_CAPABILITY_DEGRADED,
    SCANNER_CAPABILITY_FULL,
    SCANNER_MODEL_SETTINGS,
    SCANNER_REQUEST_TIMEOUT_OPTIONS,
    SCANNER_REQUEST_TIMEOUT_SETTINGS,
    ScanProvider,
    ProviderRequestRejectedError,
    allowed_models,
    anthropic_enabled,
    configured_provider_name,
    enabled_providers,
    image_part,
    openai_base_url,
    openai_enabled,
    openai_requires_key,
    normalize_scanner_request_timeout,
    provider_key_help_url,
    provider_label,
    resolve_model,
    resolve_provider_name,
    resolve_scanner_request_timeout,
    scanner_capability_mode,
    scanner_capability_proof,
    SCANNER_GEMINI_FALLBACK_SETTING_KEY,
    SCANNER_PROVIDER_SETTING,
    SCANNER_PROVIDER_GUIDE_URL,
    text_part,
)

router = APIRouter()
logger = logging.getLogger(__name__)
PHOTO_PREFERENCE_SETTING_KEY = "prefer_own_card_photos"
HOLO_EFFECTS_SETTING_KEY = "holo_effects_enabled"
OFFLINE_COLLECTION_SETTING_KEY = "offline_collection_enabled"

MANAGED_SCANNER_KEYS = {
    *SCANNER_API_KEY_SETTINGS.values(),
    SCANNER_PROVIDER_SETTING,
    *SCANNER_MODEL_SETTINGS.values(),
    *SCANNER_REQUEST_TIMEOUT_SETTINGS.values(),
    *SCANNER_CUSTOM_MODEL_SETTINGS.values(),
    *SCANNER_CAPABILITY_SETTINGS.values(),
    # Prevent the removed PR prototype settings from being recreated through
    # the legacy generic endpoint.
    "scanner_model",
    "scanner_visual_verification",
}


class ScannerConfigurationUpdate(BaseModel):
    provider: str
    model: str
    api_key: str | None = None
    clear_api_key: bool = False
    custom_model: bool = False
    save_on_success: bool = False
    accept_degraded_visual_verification: bool = False
    request_timeout_seconds: int | None = None


class WhatTrackKeyUpdate(BaseModel):
    api_key: str


SCANNER_TEST_IMAGE_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAIAAAAlC+aJAAAAYElEQVR4nO3PQQ0AIBDAMMC/"
    "50MEj4ZkVbDtWbN+dnTAqwa0BrQGtAa0BrQGtAa0BrQGtAa0BrQGtAa0BrQGtAa0BrQGtAa0"
    "BrQGtAa0BrQGtAa0BrQGtAa0BrQGtAa0C2IYAn6MoAmGAAAAAElFTkSuQmCC"
)
SCANNER_TEST_SECOND_IMAGE_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAIAAAAlC+aJAAAAX0lEQVR4nO3PQQ0AIBDAsAP/"
    "nkEEj4ZkVbCtOfO1rQNeNaA1oDWgNaA1oDWgNaA1oDWgNaA1oDWgNaA1oDWgNaA1oDWgNaA1"
    "oDWgNaA1oDWgNaA1oDWgNaA1oDWgNaBdUYYBf0t7CUEAAAAASUVORK5CYII="
)

# Settings that must not be written through the generic settings endpoints,
# because changing them has constraints the dedicated endpoint owns. Writing
# multi_user_mode directly would bypass the USER_MODE environment lock and the
# confirmation shown by the settings page.
DEDICATED_ENDPOINT_KEYS = {
    "multi_user_mode": {
        "label": "Multi-user mode",
        "endpoint": "/api/auth/mode",
    },
    # Checked before it is stored, and never returned.
    WHATTRACK_KEY_SETTING: {
        "label": "The WhatTrack key",
        "endpoint": "/api/settings/whattrack",
    },
}


def _refuse_dedicated_setting(key: str) -> None:
    dedicated = DEDICATED_ENDPOINT_KEYS.get(key)
    if dedicated:
        raise HTTPException(
            status_code=409,
            detail=(
                f"{dedicated['label']} can only be changed through "
                f"{dedicated['endpoint']}"
            ),
        )


ADMIN_ONLY_KEYS = {
    "full_sync_interval_days", "price_sync_interval_minutes", "multi_user_mode",
    "tcgdex_sync_languages", "debug_mode",
    "cross_language_price_fallback", "cross_language_image_fallback",
    DIGITAL_SETS_SETTING_KEY,
    PUBLIC_PROFILES_SETTING_KEY,
    # Read directly by services/scheduler.py and services/artwork_backfill.py.
    "artwork_sweep_interval_hours", "artwork_sweep_batch_size",
}

DEFAULT_SETTINGS = {
    "trainer_name": "TRAINER",
    "full_sync_interval_days": "5",
    "price_sync_interval_minutes": "30",
    "artwork_sweep_interval_hours": "6",
    "artwork_sweep_batch_size": "40",
    "telegram_enabled": "false",
    "telegram_chat_id": "",
    "price_alerts_enabled": "false",
    "price_alert_threshold": "10",
    "language": "en",
    "currency": "EUR",
    "price_primary": "trend",
    "portfolio_display_mode": "portfolio_value",
    "price_display": '["trend", "avg", "avg1", "avg7", "avg30", "low"]',
    "set_overview_filters": "{}",
    "hidden_set_ids": "[]",
    "tcgdex_sync_languages": "en,de",
    DIGITAL_SETS_SETTING_KEY: "true",
    "cross_language_price_fallback": "true",
    "cross_language_image_fallback": "true",
    "debug_mode": "false",
    PUBLIC_PROFILES_SETTING_KEY: "false",
    SCAN_DIAGNOSTICS_SETTING_KEY: "false",
    PHOTO_PREFERENCE_SETTING_KEY: "false",
    HOLO_EFFECTS_SETTING_KEY: "true",
    OFFLINE_COLLECTION_SETTING_KEY: "false",
    SCANNER_GEMINI_FALLBACK_SETTING_KEY: "false",
}


def _normalize_tcgdex_sync_languages(value) -> str:
    try:
        return validate_tcgdex_sync_languages(value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _coerce_setting_value(key: str, value) -> str:
    if key == "tcgdex_sync_languages":
        return _normalize_tcgdex_sync_languages(value)
    if key == "price_sync_interval_minutes":
        try:
            return str(parse_price_sync_interval_minutes(value))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    if key == "full_sync_interval_days":
        try:
            return str(parse_full_sync_interval_days(value))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    if key in {
        "debug_mode", "cross_language_price_fallback",
        "cross_language_image_fallback", DIGITAL_SETS_SETTING_KEY,
        PUBLIC_PROFILES_SETTING_KEY, SCAN_DIAGNOSTICS_SETTING_KEY,
        PHOTO_PREFERENCE_SETTING_KEY, HOLO_EFFECTS_SETTING_KEY, OFFLINE_COLLECTION_SETTING_KEY,
        SCANNER_GEMINI_FALLBACK_SETTING_KEY,
    }:
        return "true" if str(value).lower() in {"true", "1", "yes", "on"} else "false"
    if key in ("artwork_sweep_interval_hours", "artwork_sweep_batch_size"):
        from services.artwork_backfill import MAX_SWEEP_BATCH_SIZE, MAX_SWEEP_INTERVAL_HOURS
        maximum = MAX_SWEEP_BATCH_SIZE if key == "artwork_sweep_batch_size" else MAX_SWEEP_INTERVAL_HOURS
        try:
            parsed = int(str(value).strip())
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail=f"{key} must be a positive integer")
        if not 1 <= parsed <= maximum:
            raise HTTPException(status_code=422, detail=f"{key} must be an integer between 1 and {maximum}")
        return str(parsed)
    if key == "portfolio_display_mode":
        normalized = str(value).strip().lower()
        if normalized not in {"portfolio_value", "capital_invested"}:
            raise HTTPException(status_code=422, detail="portfolio_display_mode is invalid")
        return normalized
    return str(value)


def _apply_setting_side_effect(db: Session, key: str, value: str) -> None:
    if key == "debug_mode":
        enabled = value == "true"
        configure_debug_logging(enabled)
        logger.info("Debug mode setting changed to %s", enabled)
    elif key == DIGITAL_SETS_SETTING_KEY:
        result = refresh_digital_catalogue_flags(db)
        logger.info(
            "Digital set visibility changed to %s; marked %s digital sets and %s digital cards",
            value == "true",
            result["sets_marked"],
            result["cards_marked"],
        )


def _get_user_settings(db: Session, user_id: int) -> dict:
    """Get all settings for a user: per-user from user_settings, global from settings."""
    result = {}

    # Only load admin-only keys from global settings
    for row in db.query(Setting).all():
        if row.key in ADMIN_ONLY_KEYS:
            result[row.key] = row.value

    # Resolve Telegram separately so server credentials never enter the response.
    for row in db.query(UserSetting).filter(UserSetting.user_id == user_id).all():
        if row.key not in MANAGED_SCANNER_KEYS:
            result[row.key] = row.value

    # Its own endpoint says whether a key is set; the key itself is never returned.
    result.pop(WHATTRACK_KEY_SETTING, None)

    for key in (TOKEN_KEY, CHAT_ID_KEY, *INTERNAL_SETTING_KEYS):
        result.pop(key, None)

    credentials = resolve_telegram_credentials(db, user_id)
    user = db.query(User).filter(User.id == user_id).first()
    for key, value, source, variable in (
        (TOKEN_KEY, credentials.token, credentials.token_source, "TELEGRAM_BOT_TOKEN"),
        (CHAT_ID_KEY, credentials.chat_id, credentials.chat_id_source, "TELEGRAM_CHAT_ID"),
    ):
        result.pop(f"{key}_source", None)
        if source:
            result[f"{key}_source"] = source
        # Preserve a legacy override's source without reflecting a matching
        # server secret. Equality does not establish how the row was created.
        matches_server = user is not None and user.role == "admin" and value == os.environ.get(variable, "")
        if source == USER_ORIGIN and not matches_server:
            result[key] = value

    for key, value in DEFAULT_SETTINGS.items():
        result.setdefault(key, value)
    result.setdefault("offline_collection_revision", "0")
    result["scan_diagnostics_available"] = "true" if trace_available() else "false"
    result["scan_diagnostics_deletion_available"] = (
        "true" if trace_deletion_available() else "false"
    )

    return result


@router.get("/")
def get_settings(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return _get_user_settings(db, current_user.id)


def _scanner_key_name(provider: str) -> str:
    return SCANNER_API_KEY_SETTINGS[provider]


def _scanner_requires_key(provider: str) -> bool:
    return provider in {GEMINI, ANTHROPIC} or openai_requires_key()


def _user_setting(db: Session, user_id: int, key: str) -> UserSetting | None:
    return db.query(UserSetting).filter(
        UserSetting.user_id == user_id, UserSetting.key == key
    ).first()


def _safe_endpoint_summary(url: str) -> str:
    """Show admins where requests go without reflecting credentials or query data."""
    try:
        parsed = urlsplit(url)
        if not parsed.scheme or not parsed.hostname:
            return "Configured endpoint"
        host = parsed.hostname
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        port = f":{parsed.port}" if parsed.port else ""
        return urlunsplit((parsed.scheme, f"{host}{port}", "", "", ""))
    except (TypeError, ValueError):
        return "Configured endpoint"


def _administrator_scanner_summary() -> dict:
    openai_hosted = openai_base_url() == DEFAULT_OPENAI_BASE_URL
    return {
        "setup_guide_url": SCANNER_PROVIDER_GUIDE_URL,
        "providers": [
            {
                "id": GEMINI,
                "label": provider_label(GEMINI),
                "enabled": True,
                "endpoint_type": "hosted",
                "endpoint": "Google Gemini API",
                "models": allowed_models(GEMINI),
                "requires_api_key": True,
            },
            {
                "id": OPENAI,
                "label": provider_label(OPENAI),
                "enabled": openai_enabled(),
                "endpoint_type": "hosted" if openai_hosted else "custom",
                "endpoint": _safe_endpoint_summary(openai_base_url()),
                "models": allowed_models(OPENAI),
                "requires_api_key": openai_requires_key(),
            },
            {
                "id": ANTHROPIC,
                "label": provider_label(ANTHROPIC),
                "enabled": anthropic_enabled(),
                "endpoint_type": "hosted",
                "endpoint": "Anthropic Messages API",
                "models": allowed_models(ANTHROPIC),
                "requires_api_key": True,
            },
        ],
    }


def _scanner_configuration(db: Session, user_id: int, *, is_admin: bool = False) -> dict:
    configured_provider = configured_provider_name(db, user_id)
    provider_unavailable = (
        configured_provider is not None
        and configured_provider not in enabled_providers()
    )
    selected = resolve_provider_name(db, user_id)
    providers = []
    for provider in enabled_providers():
        key_row = _user_setting(db, user_id, _scanner_key_name(provider))
        key_configured = bool(key_row and str(key_row.value or "").strip())
        models = allowed_models(provider)
        provider_data = {
            "id": provider,
            "label": provider_label(provider),
            "models": models,
            "default_model": models[0] if models else "",
            "selected_model": resolve_model(db, user_id, provider),
            "request_timeout_seconds": resolve_scanner_request_timeout(
                db, user_id, provider
            ),
            "requires_api_key": _scanner_requires_key(provider),
            "api_key_configured": key_configured,
            "endpoint_type": (
                "hosted"
                if provider in {GEMINI, ANTHROPIC}
                or openai_base_url() == DEFAULT_OPENAI_BASE_URL
                else "custom"
            ),
            "key_help_url": provider_key_help_url(provider),
            "setup_help_url": SCANNER_PROVIDER_GUIDE_URL,
        }
        if is_admin:
            custom_row = _user_setting(
                db, user_id, SCANNER_CUSTOM_MODEL_SETTINGS[provider]
            )
            custom_model = ((custom_row.value if custom_row else "") or "").strip()
            provider_data["custom_model_allowed"] = True
            provider_data["custom_model"] = (
                custom_model if MODEL_PATTERN.fullmatch(custom_model) else ""
            )
        providers.append(provider_data)
    active = next(item for item in providers if item["id"] == selected)
    ready = not active["requires_api_key"] or active["api_key_configured"]
    capability_mode = scanner_capability_mode(
        db, user_id, selected, active["selected_model"]
    )
    status = (
        "admin_setup_required"
        if not active["selected_model"]
        else (
            "api_key_required"
            if not ready
            else (
                "retest_required"
                if provider_unavailable or capability_mode is None
                else "ready"
            )
        )
    )
    result = {
        "provider": selected,
        "model": active["selected_model"],
        "request_timeout_seconds": active["request_timeout_seconds"],
        "request_timeout_options": list(SCANNER_REQUEST_TIMEOUT_OPTIONS),
        "providers": providers,
        "status": status,
        "visual_verification": (
            "disabled"
            if capability_mode == SCANNER_CAPABILITY_DEGRADED
            else ("automatic" if capability_mode == SCANNER_CAPABILITY_FULL else "unverified")
        ),
    }
    if is_admin:
        result["administrator"] = _administrator_scanner_summary()
    return result


def _validated_scanner_draft(
    data: ScannerConfigurationUpdate,
    db: Session,
    current_user: User,
    *,
    require_ready: bool = False,
    allow_unverified_custom_model: bool = False,
) -> tuple[str, str, str, bool, int]:
    user_id = current_user.id
    provider = data.provider.strip().lower()
    if provider not in enabled_providers():
        raise HTTPException(status_code=422, detail="This scanner provider is not enabled by the administrator.")
    model = data.model.strip()
    custom_model = model not in allowed_models(provider)
    if custom_model:
        if not data.custom_model or current_user.role != "admin":
            raise HTTPException(status_code=422, detail="Choose one of the models enabled by the administrator.")
        if not MODEL_PATTERN.fullmatch(model):
            raise HTTPException(
                status_code=422,
                detail="Enter a valid custom model identifier.",
            )
        verified = _user_setting(
            db, user_id, SCANNER_CUSTOM_MODEL_SETTINGS[provider]
        )
        verified_model = ((verified.value if verified else "") or "").strip()
        if not allow_unverified_custom_model and verified_model != model:
            raise HTTPException(
                status_code=422,
                detail="A new custom model must pass the scanner image test before it can be saved.",
            )
    if data.api_key is not None and len(data.api_key) > 4096:
        raise HTTPException(status_code=422, detail="API key is too long.")
    existing = _user_setting(db, user_id, _scanner_key_name(provider))
    credential = ((existing.value if existing else "") or "").strip()
    if data.clear_api_key:
        credential = ""
    elif data.api_key is not None:
        credential = data.api_key.strip()
    if require_ready and _scanner_requires_key(provider) and not credential:
        raise HTTPException(status_code=422, detail="An API key is required for this provider.")
    try:
        request_timeout_seconds = (
            resolve_scanner_request_timeout(db, user_id, provider)
            if data.request_timeout_seconds is None
            else normalize_scanner_request_timeout(data.request_timeout_seconds)
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return provider, model, credential, custom_model, request_timeout_seconds


def _upsert_user_setting(db: Session, user_id: int, key: str, value: str) -> None:
    row = _user_setting(db, user_id, key)
    if row:
        row.value = value
    else:
        db.add(UserSetting(user_id=user_id, key=key, value=value))


def _persist_scanner_draft(
    db: Session,
    user_id: int,
    data: ScannerConfigurationUpdate,
    provider: str,
    model: str,
    credential: str,
    custom_model: bool,
    request_timeout_seconds: int,
) -> None:
    _upsert_user_setting(db, user_id, SCANNER_PROVIDER_SETTING, provider)
    _upsert_user_setting(db, user_id, SCANNER_MODEL_SETTINGS[provider], model)
    _upsert_user_setting(
        db,
        user_id,
        SCANNER_CUSTOM_MODEL_SETTINGS[provider],
        model if custom_model else "",
    )
    _upsert_user_setting(
        db,
        user_id,
        SCANNER_REQUEST_TIMEOUT_SETTINGS[provider],
        str(request_timeout_seconds),
    )
    if data.api_key is not None or data.clear_api_key:
        _upsert_user_setting(db, user_id, _scanner_key_name(provider), credential)


def _persist_scanner_capability(
    db: Session,
    user_id: int,
    provider: str,
    model: str,
    mode: str,
) -> None:
    _upsert_user_setting(
        db,
        user_id,
        SCANNER_CAPABILITY_SETTINGS[provider],
        scanner_capability_proof(provider, model, mode),
    )


def _matches_capability_answer(text: str, expected: tuple[str, ...]) -> bool:
    """Accept harmless formatting while still requiring only the requested colors."""
    cleaned = re.sub(r"[*_`~]", "", str(text or "").upper()).strip()
    separator = r"\s*[-\u2013\u2014]\s*"
    answer = separator.join(re.escape(color) for color in expected)
    return re.fullmatch(rf"\s*{answer}\s*[.!?]?\s*", cleaned) is not None


@router.get("/scanner")
def get_scanner_configuration(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    return _scanner_configuration(db, current_user.id, is_admin=current_user.role == "admin")


@router.put("/scanner")
def update_scanner_configuration(
    data: ScannerConfigurationUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    provider, model, credential, custom_model, request_timeout_seconds = _validated_scanner_draft(
        data, db, current_user
    )
    if not (
        data.clear_api_key
        and data.api_key is None
        and provider == resolve_provider_name(db, current_user.id)
        and model == resolve_model(db, current_user.id, provider)
        and request_timeout_seconds
        == resolve_scanner_request_timeout(db, current_user.id, provider)
    ):
        raise HTTPException(
            status_code=409,
            detail="Scanner configuration changes must pass Test and save.",
        )
    _persist_scanner_draft(
        db,
        current_user.id,
        data,
        provider,
        model,
        credential,
        custom_model,
        request_timeout_seconds,
    )
    db.commit()
    return _scanner_configuration(db, current_user.id, is_admin=current_user.role == "admin")


@router.post("/scanner/test")
async def test_scanner_configuration(
    data: ScannerConfigurationUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if data.accept_degraded_visual_verification and current_user.role != "admin":
        raise HTTPException(
            status_code=403,
            detail="Only an administrator can accept reduced scanner accuracy.",
        )
    provider, model, credential, custom_model, request_timeout_seconds = _validated_scanner_draft(
        data,
        db,
        current_user,
        require_ready=True,
        allow_unverified_custom_model=True,
    )
    candidate = ScanProvider(provider, model)
    # Use the same selected response budget as real scans so a slow local model
    # is not rejected by the setup test before users can enable it.
    async with httpx.AsyncClient(timeout=request_timeout_seconds) as client:
        multi_error = None
        try:
            text, _usage = await candidate.generate_text(
                client,
                credential,
                [
                    text_part(
                        "Inspect both images in their supplied order. Identify each solid "
                        "fill color using only MAGENTA, GREEN, BLUE, or ORANGE. Reply "
                        "with exactly COLOR-COLOR and no other text."
                    ),
                    image_part("image/png", SCANNER_TEST_IMAGE_B64),
                    image_part("image/png", SCANNER_TEST_SECOND_IMAGE_B64),
                ],
                max_attempts=3,
            )
        except HTTPException as exc:
            if not (
                isinstance(exc, ProviderRequestRejectedError)
                and exc.rejection_reason == "multiple_images_unsupported"
            ):
                raise
            multi_error = exc
            text = ""

        capability_mode = SCANNER_CAPABILITY_FULL
        if not _matches_capability_answer(text, ("MAGENTA", "GREEN")):
            try:
                single_text, _usage = await candidate.generate_text(
                    client,
                    credential,
                    [
                        text_part(
                            "Identify the solid fill color in this image using only "
                            "MAGENTA, GREEN, BLUE, or ORANGE. Reply with exactly the "
                            "color and no other text."
                        ),
                        image_part("image/png", SCANNER_TEST_IMAGE_B64),
                    ],
                    max_attempts=3,
                )
            except HTTPException:
                if multi_error is not None:
                    raise multi_error
                raise
            if not _matches_capability_answer(single_text, ("MAGENTA",)):
                raise HTTPException(
                    status_code=502,
                    detail="The selected model did not complete the scanner image test.",
                )
            if provider != OPENAI:
                raise HTTPException(
                    status_code=502,
                    detail="The selected model did not complete the scanner image test.",
                )
            if current_user.role != "admin":
                raise HTTPException(
                    status_code=502,
                    detail=(
                        "This model cannot compare multiple images. Ask an administrator "
                        "to review the scanner setup."
                    ),
                )
            if not data.accept_degraded_visual_verification:
                return {
                    "status": "degraded_confirmation_required",
                    "saved": False,
                    "visual_verification": False,
                }
            capability_mode = SCANNER_CAPABILITY_DEGRADED

    if data.save_on_success:
        _persist_scanner_draft(
            db,
            current_user.id,
            data,
            provider,
            model,
            credential,
            custom_model,
            request_timeout_seconds,
        )
        _persist_scanner_capability(
            db,
            current_user.id,
            provider,
            model,
            capability_mode,
        )
        db.commit()
    return {
        "status": "ready" if capability_mode == SCANNER_CAPABILITY_FULL else "degraded",
        "saved": data.save_on_success,
        "visual_verification": capability_mode == SCANNER_CAPABILITY_FULL,
    }


def _whattrack_configuration(db: Session, user_id: int) -> dict:
    row = _user_setting(db, user_id, WHATTRACK_KEY_SETTING)
    return {"configured": bool(row and row.value), "key_help_url": WHATTRACK_KEY_HELP_URL}


@router.get("/whattrack")
def get_whattrack_configuration(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    return _whattrack_configuration(db, current_user.id)


@router.put("/whattrack")
def update_whattrack_key(
    data: WhatTrackKeyUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Store the user's own key once WhatTrack has accepted it."""
    api_key = data.api_key.strip()
    if not is_plausible_whattrack_key(api_key):
        raise HTTPException(status_code=422, detail="invalid_key")
    try:
        verify_whattrack_key(api_key)
    except WhatTrackError as error:
        status_code = {"invalid_key": 422, "limit_reached": 429}.get(error.reason, 503)
        raise HTTPException(status_code=status_code, detail=error.reason) from None
    _upsert_user_setting(db, current_user.id, WHATTRACK_KEY_SETTING, api_key)
    db.commit()
    forget_whattrack_user(current_user.id)
    return _whattrack_configuration(db, current_user.id)


@router.delete("/whattrack")
def delete_whattrack_key(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    db.query(UserSetting).filter(
        UserSetting.user_id == current_user.id, UserSetting.key == WHATTRACK_KEY_SETTING
    ).delete(synchronize_session=False)
    db.commit()
    forget_whattrack_user(current_user.id)
    return _whattrack_configuration(db, current_user.id)


@router.get("/tcgdex-languages")
def get_tcgdex_languages(current_user: User = Depends(get_current_user)):
    return {
        "languages": supported_tcgdex_language_payload(),
        "default": list(DEFAULT_TCGDEX_SYNC_LANGUAGES),
        "english_fallback": "en",
    }


@router.get("/tcgdex-filter-languages")
def get_tcgdex_filter_languages(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    visible_codes = set(get_visible_filter_languages(db, current_user.id))
    return {
        "languages": [
            language for language in supported_tcgdex_language_payload()
            if language["code"] in visible_codes
        ],
    }


@router.put("/")
def update_settings(data: dict, db: Session = Depends(get_db), current_user: User = Depends(get_current_user), request: Request = None):
    if "offline_collection_revision" in data:
        raise HTTPException(status_code=422, detail="Offline preference revision is read-only")
    if OFFLINE_COLLECTION_SETTING_KEY in data:
        # Lock an existing account row, including on the first preference save.
        # PostgreSQL's row lock orders revision reads and writes across tabs and
        # workers; a timed-out older HTTP request cannot overwrite a newer save.
        db.query(User).filter(User.id == current_user.id).with_for_update().first()
        revision_row = db.query(UserSetting).filter(
            UserSetting.user_id == current_user.id,
            UserSetting.key == "offline_collection_revision",
        ).populate_existing().first()
        revision = revision_row.value if revision_row else "0"
        expected = request.headers.get("x-offline-preference-revision") if request else None
        if expected is not None and expected != revision:
            raise HTTPException(status_code=409, detail="Offline preference changed; reload its revision and retry")
        next_revision = str(int(revision) + 1)
        if revision_row:
            revision_row.value = next_revision
        else:
            db.add(UserSetting(user_id=current_user.id, key="offline_collection_revision", value=next_revision))
    if MANAGED_SCANNER_KEYS.intersection(data):
        raise HTTPException(
            status_code=409,
            detail="Use the atomic scanner configuration endpoint for scanner settings.",
        )
    if INTERNAL_SETTING_KEYS.intersection(data):
        raise HTTPException(status_code=422, detail="Internal setting")
    pending_side_effects = []
    for key, value in data.items():
        _refuse_dedicated_setting(key)
        coerced_value = _coerce_setting_value(key, value)
        if key in ADMIN_ONLY_KEYS:
            if current_user.role != "admin":
                if key == PUBLIC_PROFILES_SETTING_KEY:
                    raise HTTPException(status_code=403, detail="Admin only")
                continue
            row = db.query(Setting).filter(Setting.key == key).first()
            if row:
                row.value = coerced_value
            else:
                db.add(Setting(key=key, value=coerced_value))
            pending_side_effects.append((key, coerced_value))
        else:
            row = db.query(UserSetting).filter(
                UserSetting.user_id == current_user.id, UserSetting.key == key
            ).first()
            if row:
                row.value = coerced_value
            else:
                db.add(UserSetting(user_id=current_user.id, key=key, value=coerced_value))
        record_user_origin(db, current_user.id, key, coerced_value)
    for key, value in pending_side_effects:
        _apply_setting_side_effect(db, key, value)
    db.commit()
    return _get_user_settings(db, current_user.id)


@router.get("/debug-log")
def download_debug_log(current_user: User = Depends(get_current_user)):
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin only")
    path = get_debug_log_path()
    return Response(
        content=path.read_bytes(),
        media_type="text/plain; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="pokecollector-debug.log"',
            "Cache-Control": "no-store",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )


@router.delete("/scan-diagnostics")
def delete_scan_diagnostics(
    current_user: User = Depends(get_current_user),
):
    try:
        deleted = delete_user_traces(current_user.id)
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail="Stored scanner diagnostics could not be deleted.",
        ) from exc
    return {"deleted": deleted}


@router.delete("/card-photos")
def delete_card_photos(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Permanently delete only this user's private collection-card photos."""
    deleted = db.query(CollectionCardPhoto).filter(
        CollectionCardPhoto.user_id == current_user.id,
    ).delete(synchronize_session=False)
    db.commit()
    return {"deleted": int(deleted or 0)}


@router.get("/telegram_status")
def get_telegram_status(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    credentials = resolve_telegram_credentials(db, current_user.id)
    return {"configured": bool(credentials.token and credentials.chat_id)}


@router.get("/exchange-rate")
def get_exchange_rate(
    from_currency: str = Query(alias="from"),
    to_currency: str = Query(alias="to"),
):
    try:
        source, target = normalize_currency_pair(from_currency, to_currency)
    except ExchangeRateError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    if source not in {"EUR", "USD"}:
        raise HTTPException(status_code=422, detail="Unsupported conversion base")

    try:
        quote = get_cached_exchange_rate(source, target)
    except ExchangeRateUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    return {"from": source, "to": target, **quote}


@router.get("/currencies")
def get_currencies(_current_user: User = Depends(get_current_user)):
    try:
        return get_currency_metadata()
    except CurrencyMetadataUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None


@router.get("/{key}")
def get_setting(key: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    if key in MANAGED_SCANNER_KEYS:
        raise HTTPException(
            status_code=409,
            detail="Use the scanner configuration endpoint for scanner settings.",
        )
    if key == "sync_interval_hours":
        settings = _get_user_settings(db, current_user.id)
        days = int(settings.get("full_sync_interval_days", "5"))
        return {"key": key, "value": str(days * 24)}
    settings = _get_user_settings(db, current_user.id)
    source = settings.get(f"{key}_source")
    if key in settings:
        payload = {"key": key, "value": settings[key]}
    elif source:
        # The value is deliberately withheld (for example a token coming from
        # the environment); report where it came from so the UI can explain it.
        payload = {"key": key, "value": "", "source": source}
    else:
        raise HTTPException(status_code=404, detail=f"Setting {key} not found")
    if source and "source" not in payload:
        payload["source"] = source
    return payload


@router.post("/{key}")
def set_setting(key: str, body: dict, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    if key in MANAGED_SCANNER_KEYS:
        raise HTTPException(
            status_code=409,
            detail="Use the atomic scanner configuration endpoint for scanner settings.",
        )
    if key in INTERNAL_SETTING_KEYS:
        raise HTTPException(status_code=422, detail="Internal setting")
    _refuse_dedicated_setting(key)
    value = _coerce_setting_value(key, body.get("value", ""))
    if key in ADMIN_ONLY_KEYS:
        if current_user.role != "admin":
            raise HTTPException(status_code=403, detail="Admin only")
        row = db.query(Setting).filter(Setting.key == key).first()
        if row:
            row.value = value
        else:
            db.add(Setting(key=key, value=value))
        pending_side_effect = (key, value)
    else:
        row = db.query(UserSetting).filter(
            UserSetting.user_id == current_user.id, UserSetting.key == key
        ).first()
        if row:
            row.value = value
        else:
            db.add(UserSetting(user_id=current_user.id, key=key, value=value))
    if key in ADMIN_ONLY_KEYS:
        _apply_setting_side_effect(db, *pending_side_effect)
    record_user_origin(db, current_user.id, key, value)
    db.commit()
    return {"key": key, "value": value}
