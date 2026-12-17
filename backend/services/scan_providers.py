"""Vision providers for the card scanner.

Gemini stays the default and its request path is untouched: this module calls the
existing post_gemini_generate() rather than reimplementing it, so Gemini keeps its
own retry, rate limiting and quota handling exactly as before.

The second provider speaks the OpenAI chat-completions API, which covers hosted
OpenAI and any compatible local server (Ollama, llama.cpp, LM Studio).

The third provider speaks Anthropic's native Messages API. Its endpoint is fixed,
like Gemini's, so it adds no administrator- or user-controlled URL.

Two rules shape the design:

- The base URL is read from the environment only. A user-supplied backend URL would
  let any account point the server at an arbitrary host, which is a server-side
  request forgery. Administrators configure the endpoint; users only choose between
  the providers the administrator has made available.
- Gemini retains its existing paced per-key limiter. Other providers persist only
  upstream blocks: hosted scopes use a non-reversible key fingerprint and keyless
  local scopes use the administrator-controlled endpoint.
"""

import base64
import datetime
import io
import json
import logging
import math
import os
import re
from contextlib import nullcontext
from email.utils import parsedate_to_datetime

import httpx
from fastapi import HTTPException
from sqlalchemy.orm import Session

from models import User, UserSetting

logger = logging.getLogger(__name__)

GEMINI = "gemini"
OPENAI = "openai"
ANTHROPIC = "anthropic"
SCANNER_PROVIDER_SETTING = "scanner_provider"
SCANNER_API_KEY_SETTINGS: dict[str, str] = {
    GEMINI: "gemini_api_key",
    OPENAI: "openai_api_key",
    ANTHROPIC: "anthropic_api_key",
}
SCANNER_MODEL_SETTINGS = {
    GEMINI: "scanner_model_gemini",
    OPENAI: "scanner_model_openai",
    ANTHROPIC: "scanner_model_anthropic",
}
SCANNER_REQUEST_TIMEOUT_SETTINGS = {
    GEMINI: "scanner_request_timeout_gemini",
    OPENAI: "scanner_request_timeout_openai",
    ANTHROPIC: "scanner_request_timeout_anthropic",
}
SCANNER_REQUEST_TIMEOUT_OPTIONS = (30, 60, 120, 180)
DEFAULT_SCANNER_REQUEST_TIMEOUT_SECONDS = SCANNER_REQUEST_TIMEOUT_OPTIONS[0]
MAX_SCANNER_REQUEST_TIMEOUT_SECONDS = SCANNER_REQUEST_TIMEOUT_OPTIONS[-1]
SCANNER_CUSTOM_MODEL_SETTINGS = {
    GEMINI: "scanner_custom_model_gemini",
    OPENAI: "scanner_custom_model_openai",
    ANTHROPIC: "scanner_custom_model_anthropic",
}
SCANNER_CAPABILITY_SETTINGS = {
    GEMINI: "scanner_capability_gemini",
    OPENAI: "scanner_capability_openai",
    ANTHROPIC: "scanner_capability_anthropic",
}
SCANNER_CAPABILITY_FULL = "full"
SCANNER_CAPABILITY_DEGRADED = "degraded"
SCANNER_CAPABILITY_VERSION = 1

# Opt-in, off by default: retry with Gemini when the OpenAI-compatible
# provider could not confidently identify a card on its own. Gemini-as-primary
# has nothing to fall back to, so this only ever applies the other direction.
SCANNER_GEMINI_FALLBACK_SETTING_KEY = "scanner_gemini_fallback"

DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
# The OpenAI counterpart to DEFAULT_GEMINI_MODEL: what an installation uses when
# no model is configured. Chosen on measured card-scanning behaviour rather than
# headline price, and overridable per installation and per user.
DEFAULT_OPENAI_MODEL = "gpt-5.6-luna"
# Anthropic's Messages API is a fixed hosted endpoint, like Gemini's: there is
# no base URL to configure, so no account can redirect scans to another host.
ANTHROPIC_MESSAGES_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_API_VERSION = "2023-06-01"
# The least expensive current Claude model. Administrators can raise it per
# installation, and offer more through ANTHROPIC_ALLOWED_MODELS.
DEFAULT_ANTHROPIC_MODEL = "claude-haiku-5-5"
SCANNER_PROVIDER_GUIDE_URL = (
    "https://github.com/Git-Romer/pokecollector/blob/main/docs/scanner-providers.md"
)
GEMINI_API_KEY_HELP_URL = "https://aistudio.google.com/apikey"
OPENAI_API_KEY_HELP_URL = "https://platform.openai.com/api-keys"
ANTHROPIC_API_KEY_HELP_URL = "https://platform.claude.com/settings/keys"

OPENAI_TRANSIENT_STATUS_CODES = {408, 425, 500, 502, 503, 504}
# max_tokens is mandatory on the Messages API. Scanner answers are short JSON,
# but current Claude models think by default and the cap covers thinking and
# the answer together, so a tight value could cut the answer off.
ANTHROPIC_MAX_TOKENS = 16000
# 529 is Anthropic's "overloaded" status.
ANTHROPIC_TRANSIENT_STATUS_CODES = {500, 504, 529}
# Reduce larger scan/reference payloads conservatively. This is an application
# threshold, not the first-party Messages API's per-image size limit.
ANTHROPIC_MAX_IMAGE_BYTES = 3_500_000
ANTHROPIC_IMAGE_LONG_EDGE = 1568
MODEL_PATTERN = re.compile(r"[A-Za-z0-9._:/-]{1,100}")


def openai_base_url() -> str:
    """Where OpenAI-compatible requests go, set by the administrator.

    Stripped before the fallback, because a value of only whitespace is truthy and
    would otherwise pass through as an empty base URL.
    """
    configured = (os.environ.get("OPENAI_BASE_URL") or "").strip().rstrip("/")
    return configured or DEFAULT_OPENAI_BASE_URL


def openai_chat_completions_url() -> str:
    return f"{openai_base_url()}/chat/completions"


def openai_model() -> str:
    return (os.environ.get("OPENAI_MODEL") or "").strip() or DEFAULT_OPENAI_MODEL


def _env_bool(name: str, default: bool) -> bool:
    value = (os.environ.get(name) or "").strip().lower()
    if not value:
        return default
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    return default


def openai_enabled() -> bool:
    """OpenAI-compatible scanning is opt-in at installation level."""
    return _env_bool("OPENAI_SCANNER_ENABLED", False)


def openai_requires_key() -> bool:
    default = openai_base_url() == DEFAULT_OPENAI_BASE_URL
    return _env_bool("OPENAI_API_KEY_REQUIRED", default)


def anthropic_enabled() -> bool:
    """Anthropic scanning is opt-in at installation level."""
    return _env_bool("ANTHROPIC_SCANNER_ENABLED", False)


def anthropic_model() -> str:
    return (os.environ.get("ANTHROPIC_MODEL") or "").strip() or DEFAULT_ANTHROPIC_MODEL


def provider_label(provider: str) -> str:
    """Return an administrator-controlled display label, never raw markup."""
    if provider == GEMINI:
        return "Gemini"
    if provider == ANTHROPIC:
        return "Anthropic Claude"
    fallback = "OpenAI" if openai_base_url() == DEFAULT_OPENAI_BASE_URL else "OpenAI-compatible"
    configured = " ".join((os.environ.get("OPENAI_PROVIDER_LABEL") or "").split())
    if not configured or len(configured) > 60 or any(ord(char) < 32 for char in configured):
        return fallback
    return configured


def provider_key_help_url(provider: str) -> str | None:
    if provider == GEMINI:
        return GEMINI_API_KEY_HELP_URL
    if provider == ANTHROPIC:
        return ANTHROPIC_API_KEY_HELP_URL
    if openai_base_url() == DEFAULT_OPENAI_BASE_URL:
        return OPENAI_API_KEY_HELP_URL
    return None


def _allowed_models(env_name: str, installation_model: str) -> list[str]:
    values = [part.strip() for part in (os.environ.get(env_name) or "").split(",")]
    models = []
    for value in [installation_model, *values]:
        if value and MODEL_PATTERN.fullmatch(value) and value not in models:
            models.append(value)
    return models


def installation_model(provider: str) -> str:
    if provider == GEMINI:
        from api.recognize import get_gemini_model

        return get_gemini_model()
    if provider == ANTHROPIC:
        return anthropic_model()
    return openai_model()


def allowed_models(provider: str) -> list[str]:
    if provider == GEMINI:
        return _allowed_models("GEMINI_ALLOWED_MODELS", installation_model(provider))
    if provider == ANTHROPIC:
        return _allowed_models("ANTHROPIC_ALLOWED_MODELS", installation_model(provider))
    return _allowed_models("OPENAI_ALLOWED_MODELS", installation_model(provider))


def enabled_providers() -> tuple[str, ...]:
    providers = [GEMINI]
    if openai_enabled():
        providers.append(OPENAI)
    if anthropic_enabled():
        providers.append(ANTHROPIC)
    return tuple(providers)


def _capability_endpoint_fingerprint(provider: str) -> str:
    """Bind capability proof to an endpoint without storing endpoint credentials."""
    from services.auth import secret_fingerprint

    if provider == GEMINI:
        endpoint = "google-gemini-api"
    elif provider == ANTHROPIC:
        endpoint = ANTHROPIC_MESSAGES_URL
    else:
        endpoint = openai_base_url()
    return secret_fingerprint("scanner-capability-endpoint", f"{provider}\0{endpoint}")


def scanner_capability_proof(provider: str, model: str, mode: str) -> str:
    if mode not in {SCANNER_CAPABILITY_FULL, SCANNER_CAPABILITY_DEGRADED}:
        raise ValueError("Unsupported scanner capability mode")
    return json.dumps(
        {
            "version": SCANNER_CAPABILITY_VERSION,
            "model": model,
            "endpoint_fingerprint": _capability_endpoint_fingerprint(provider),
            "mode": mode,
        },
        sort_keys=True,
        separators=(",", ":"),
    )


def scanner_capability_mode(
    db: Session,
    user_id: int | None,
    provider: str,
    model: str,
) -> str | None:
    """Return the capability proved for this exact provider, model, and endpoint.

    Gemini keeps its established automatic visual-verification behaviour. An
    OpenAI-compatible endpoint is opt-in and must carry a reusable proof so an
    administrator changing OPENAI_BASE_URL cannot accidentally reuse a result
    obtained from a different server. Anthropic is opt-in too and carries the
    same proof, bound to its model and fixed endpoint.
    """
    if provider == GEMINI:
        return SCANNER_CAPABILITY_FULL
    if user_id is None:
        return None
    row = (
        db.query(UserSetting)
        .filter(
            UserSetting.user_id == user_id,
            UserSetting.key == SCANNER_CAPABILITY_SETTINGS[provider],
        )
        .first()
    )
    try:
        proof = json.loads((row.value if row else "") or "")
    except (TypeError, ValueError):
        return None
    if not isinstance(proof, dict):
        return None
    if proof.get("version") != SCANNER_CAPABILITY_VERSION:
        return None
    if proof.get("model") != model:
        return None
    if proof.get("endpoint_fingerprint") != _capability_endpoint_fingerprint(provider):
        return None
    mode = proof.get("mode")
    return mode if mode in {SCANNER_CAPABILITY_FULL, SCANNER_CAPABILITY_DEGRADED} else None


def require_scanner_capability_mode(
    db: Session,
    user_id: int | None,
    provider: str,
    model: str,
) -> str:
    """Require a proof for opt-in providers before any scan reaches them."""
    mode = scanner_capability_mode(db, user_id, provider, model)
    if provider != GEMINI and mode is None:
        raise HTTPException(
            status_code=409,
            detail=(
                "The scanner provider or endpoint changed. Test and save it again "
                "in Scanner Settings before scanning."
            ),
        )
    return mode or SCANNER_CAPABILITY_FULL


def resolve_model(db: Session, user_id: int | None, provider: str) -> str:
    """Resolve a provider-specific model, constrained by the admin allowlist."""
    models = allowed_models(provider)
    if user_id is None:
        return models[0] if models else ""
    row = (
        db.query(UserSetting)
        .filter(
            UserSetting.user_id == user_id,
            UserSetting.key == SCANNER_MODEL_SETTINGS[provider],
        )
        .first()
    )
    selected = ((row.value if row else "") or "").strip()
    if selected in models:
        return selected

    custom_row = (
        db.query(UserSetting)
        .filter(
            UserSetting.user_id == user_id,
            UserSetting.key == SCANNER_CUSTOM_MODEL_SETTINGS[provider],
        )
        .first()
    )
    custom_model = ((custom_row.value if custom_row else "") or "").strip()
    if custom_model == selected and MODEL_PATTERN.fullmatch(custom_model):
        user = db.query(User).filter(User.id == user_id).first()
        if user and user.role == "admin":
            return custom_model
    return models[0] if models else ""


def normalize_scanner_request_timeout(value: object) -> int:
    """Accept only the bounded timeout choices exposed by Scanner Settings."""
    try:
        timeout = int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError("Choose a supported scanner response timeout.") from exc
    if timeout not in SCANNER_REQUEST_TIMEOUT_OPTIONS:
        raise ValueError("Choose a supported scanner response timeout.")
    return timeout


def resolve_scanner_request_timeout(
    db: Session,
    user_id: int | None,
    provider: str,
) -> int:
    """Return a safe provider-specific timeout, defaulting legacy/bad rows."""
    if user_id is None:
        return DEFAULT_SCANNER_REQUEST_TIMEOUT_SECONDS
    row = (
        db.query(UserSetting)
        .filter(
            UserSetting.user_id == user_id,
            UserSetting.key == SCANNER_REQUEST_TIMEOUT_SETTINGS[provider],
        )
        .first()
    )
    try:
        return normalize_scanner_request_timeout(row.value if row else None)
    except ValueError:
        return DEFAULT_SCANNER_REQUEST_TIMEOUT_SECONDS


def configured_provider_name(db: Session, user_id: int | None) -> str | None:
    """Return a recognized stored provider without applying availability fallback."""
    if user_id is None:
        return None
    row = (
        db.query(UserSetting)
        .filter(UserSetting.user_id == user_id, UserSetting.key == SCANNER_PROVIDER_SETTING)
        .first()
    )
    value = ((row.value if row else "") or "").strip().lower()
    return value if value in {GEMINI, OPENAI, ANTHROPIC} else None


def gemini_fallback_enabled(db: Session, user_id: int | None) -> bool:
    """Whether this user opted in to retrying an unconfident OpenAI-provider
    scan with Gemini. Off by default; only meaningful for OPENAI as primary."""
    if user_id is None:
        return False
    row = (
        db.query(UserSetting)
        .filter(
            UserSetting.user_id == user_id,
            UserSetting.key == SCANNER_GEMINI_FALLBACK_SETTING_KEY,
        )
        .first()
    )
    return (row.value if row else "") == "true"


def resolve_provider_name(
    db: Session,
    user_id: int | None,
    *,
    require_enabled: bool = False,
) -> str:
    """Which provider this user selected, defaulting legacy values to Gemini.

    An unrecognised stored value falls back rather than raising: settings validation
    rejects bad input at write time, and a scan is the wrong place to fail over a
    configuration typo. A recognised provider that an administrator later disables
    may fall back only while rendering Settings. Runtime provider resolution fails
    closed so a card photo can never be rerouted to another provider silently.
    """
    value = configured_provider_name(db, user_id)
    if value is None:
        return GEMINI
    if value not in enabled_providers():
        if require_enabled:
            raise HTTPException(
                status_code=409,
                detail=(
                    "Your selected scanner provider is no longer enabled. Choose and "
                    "test an available provider in Scanner Settings before scanning."
                ),
            )
        return GEMINI
    return value


class ProviderRateLimitError(HTTPException):
    """A 429 carrying the retry metadata scan_queue reads off the exception.

    scan_queue._scan_error_from_http() pulls retry_after_seconds and
    retry_reason by getattr, so a plain HTTPException would be retried with no
    backoff at all.
    """

    def __init__(
        self, *, retry_after_seconds: float | None, detail: str, reason: str = "rate_limit"
    ):
        self.retry_after_seconds = (
            float(retry_after_seconds) if retry_after_seconds else None
        )
        self.retry_reason = reason
        headers = None
        if self.retry_after_seconds:
            headers = {"Retry-After": str(max(1, int(self.retry_after_seconds + 0.999)))}
        super().__init__(status_code=429, detail=detail, headers=headers)


class ProviderRequestRejectedError(HTTPException):
    """A safe provider rejection with an internal, machine-readable reason."""

    def __init__(self, *, detail: str, reason: str = "request_rejected"):
        self.rejection_reason = reason
        super().__init__(status_code=400, detail=detail)


def openai_error_code(resp: httpx.Response) -> tuple[str, str]:
    """Return bounded machine-readable classification, never provider prose."""
    try:
        payload = resp.json()
    except Exception:
        return "", ""
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            error_type = str(error.get("type") or "")[:80]
            code = str(error.get("code") or "")[:80]
            safe = re.compile(r"[A-Za-z0-9_.-]{0,80}")
            return (
                error_type if safe.fullmatch(error_type) else "",
                code if safe.fullmatch(code) else "",
            )
    return "", ""


def openai_rejection_reason(resp: httpx.Response) -> str:
    """Classify only known-safe rejection shapes without returning provider prose."""
    error_type, error_code = openai_error_code(resp)
    machine_values = {error_type.lower(), error_code.lower()}
    if machine_values & {
        "multiple_images_not_supported",
        "multiple_images_unsupported",
        "too_many_images",
    }:
        return "multiple_images_unsupported"
    try:
        payload = resp.json()
    except Exception:
        return "request_rejected"
    message = ""
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            message = str(error.get("message") or "")
        elif isinstance(error, str):
            message = error
    normalized = " ".join(message.lower()[:2000].split())
    multi_image_markers = (
        "multiple images are not supported",
        "multiple images not supported",
        "does not support multiple images",
        "doesn't support multiple images",
        "only one image is supported",
        "supports only one image",
        "at most one image",
        "more than one image",
        "too many images",
        "multi-image input is not supported",
    )
    return (
        "multiple_images_unsupported"
        if any(marker in normalized for marker in multi_image_markers)
        else "request_rejected"
    )


# Match the queue's 14-day retention ceiling and keep hostile values inside what
# timedelta and the Retry-After header can safely represent.
MAX_RETRY_AFTER_SECONDS = 14 * 24 * 60 * 60


def openai_retry_after_seconds(resp: httpx.Response) -> float | None:
    raw = resp.headers.get("retry-after")
    if raw:
        try:
            value = float(raw)
        except (TypeError, ValueError):
            try:
                target = parsedate_to_datetime(raw)
                if target.tzinfo is None:
                    target = target.replace(tzinfo=datetime.timezone.utc)
                date_header = resp.headers.get("date")
                baseline = parsedate_to_datetime(date_header) if date_header else None
                if baseline is None:
                    baseline = datetime.datetime.now(datetime.timezone.utc)
                elif baseline.tzinfo is None:
                    baseline = baseline.replace(tzinfo=datetime.timezone.utc)
                value = (target - baseline).total_seconds()
            except (TypeError, ValueError, OverflowError):
                value = 0
        if math.isfinite(value) and value > 0:
            return min(value, MAX_RETRY_AFTER_SECONDS)

    resets = []
    for name in ("x-ratelimit-reset-requests", "x-ratelimit-reset-tokens"):
        value = _parse_reset_duration(resp.headers.get(name, ""))
        if value:
            resets.append(value)
    return min(max(resets), MAX_RETRY_AFTER_SECONDS) if resets else None


def _parse_reset_duration(raw: str) -> float | None:
    raw = str(raw or "").strip().lower()
    if not raw:
        return None
    factors = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0, "d": 86400.0}
    parts = list(re.finditer(r"(\d+(?:\.\d+)?)(ms|s|m|h|d)", raw))
    if not parts or "".join(part.group(0) for part in parts) != raw:
        return None
    total = sum(float(part.group(1)) * factors[part.group(2)] for part in parts)
    return total if math.isfinite(total) and total > 0 else None


def _openai_content(parts: list[dict]) -> list[dict]:
    """Turn neutral parts into OpenAI content blocks.

    Neutral part shapes, shared with the Gemini serialiser:
        {"text": "..."}
        {"image": {"mime_type": "image/jpeg", "data": "<base64>"}}
    """
    content = []
    for part in parts:
        if "text" in part:
            content.append({"type": "text", "text": part["text"]})
        elif "image" in part:
            image = part["image"]
            mime = image.get("mime_type") or "image/jpeg"
            content.append({
                "type": "image_url",
                "image_url": {"url": f"data:{mime};base64,{image['data']}"},
            })
    return content


def _gemini_parts(parts: list[dict]) -> list[dict]:
    """Turn neutral parts into Gemini parts, the shape it already expects."""
    converted = []
    for part in parts:
        if "text" in part:
            converted.append({"text": part["text"]})
        elif "image" in part:
            image = part["image"]
            converted.append({"inline_data": {
                "mime_type": image.get("mime_type") or "image/jpeg",
                "data": image["data"],
            }})
    return converted


def _fit_image_for_anthropic(mime_type: str, data_b64: str) -> tuple[str, str]:
    """Reduce payload size for images above the application's threshold.

    Images within the threshold are returned exactly as received. One that cannot
    be decoded is passed through too, so the provider's own rejection is mapped
    like any other instead of surfacing here as a server error.
    """
    # Base64 carries three bytes in four characters, so this bounds the decoded
    # size without decoding every ordinary image.
    if len(data_b64) * 3 // 4 <= ANTHROPIC_MAX_IMAGE_BYTES:
        return mime_type, data_b64
    try:
        raw = base64.b64decode(data_b64)
        if len(raw) <= ANTHROPIC_MAX_IMAGE_BYTES:
            return mime_type, data_b64

        from PIL import Image

        with Image.open(io.BytesIO(raw)) as image:
            image.thumbnail((ANTHROPIC_IMAGE_LONG_EDGE, ANTHROPIC_IMAGE_LONG_EDGE))
            if image.mode in {"RGBA", "LA", "PA"} or "transparency" in image.info:
                # JPEG has no alpha channel; flatten onto white rather than
                # letting transparent areas turn black.
                rgba = image.convert("RGBA")
                flattened = Image.new("RGB", rgba.size, (255, 255, 255))
                flattened.paste(rgba, mask=rgba.getchannel("A"))
            else:
                flattened = image.convert("RGB")
            buffer = io.BytesIO()
            flattened.save(buffer, format="JPEG", quality=90)
    except Exception:
        return mime_type, data_b64
    return "image/jpeg", base64.b64encode(buffer.getvalue()).decode()


def _anthropic_content(parts: list[dict]) -> list[dict]:
    """Turn neutral parts into Messages API content blocks."""
    content = []
    for part in parts:
        if "text" in part:
            content.append({"type": "text", "text": part["text"]})
        elif "image" in part:
            image = part["image"]
            mime, data = _fit_image_for_anthropic(
                image.get("mime_type") or "image/jpeg", image["data"]
            )
            content.append({
                "type": "image",
                "source": {"type": "base64", "media_type": mime, "data": data},
            })
    return content


def image_part(mime_type: str | None, data_b64: str) -> dict:
    return {"image": {"mime_type": mime_type or "image/jpeg", "data": data_b64}}


def text_part(text: str) -> dict:
    return {"text": text}


def image_part_from_bytes(mime_type: str | None, raw: bytes) -> dict:
    return image_part(mime_type, base64.b64encode(raw).decode())


async def post_openai_chat(
    client: httpx.AsyncClient,
    url: str,
    api_key: str,
    payload: dict,
    *,
    max_attempts: int = 3,
) -> httpx.Response:
    """Call a compatible endpoint and normalize its errors for the shared queue."""
    import asyncio
    from services.provider_rate_limit import (
        ProviderScopeBlockedError,
        penalize_provider_scope,
        provider_scope_fingerprint,
        raise_if_provider_blocked,
        record_provider_scope_success,
    )

    last_error = None
    scope = provider_scope_fingerprint(OPENAI, url, api_key)
    for attempt in range(max_attempts):
        try:
            try:
                raise_if_provider_blocked(scope)
            except ProviderScopeBlockedError as exc:
                raise ProviderRateLimitError(
                    retry_after_seconds=exc.retry_after_seconds,
                    detail="The scanner provider is rate limited. Please try again shortly.",
                    reason=exc.reason,
                ) from None
            headers = {"Content-Type": "application/json"}
            # Sent only when there is one. A local server rejects, or ignores, an
            # Authorization header carrying an empty bearer token.
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"

            request_started_at = datetime.datetime.utcnow()
            resp = await client.post(url, headers=headers, json=payload)

            if resp.status_code == 429:
                error_type, error_code = openai_error_code(resp)
                classification = {error_type.lower(), error_code.lower()}
                if classification & {
                    "insufficient_quota",
                    "billing_hard_limit_reached",
                    "billing_not_active",
                    "account_deactivated",
                }:
                    raise ProviderRequestRejectedError(
                        detail=(
                            "The scanner provider has no usable billing quota. "
                            "Check the provider account or choose another provider."
                        ),
                        reason="billing",
                    )
                delay = penalize_provider_scope(
                    scope,
                    OPENAI,
                    seconds=openai_retry_after_seconds(resp),
                    reason="rate_limit",
                )
                raise ProviderRateLimitError(
                    retry_after_seconds=delay,
                    detail="The scanner provider is rate limited. Please try again shortly.",
                )
            if resp.status_code in {401, 403}:
                if openai_requires_key():
                    detail = "The OpenAI API key was rejected. Please check it in Settings."
                else:
                    detail = "The scanner endpoint rejected the request."
                raise ProviderRequestRejectedError(detail=detail, reason="authentication")
            if resp.status_code in {400, 409, 422}:
                raise ProviderRequestRejectedError(
                    detail=(
                        "The scanner provider rejected this request. The image or "
                        "model options may not be supported."
                    ),
                    reason=openai_rejection_reason(resp),
                )
            if resp.status_code == 413:
                raise ProviderRequestRejectedError(
                    detail="The scanner provider rejected the request because it was too large.",
                    reason="request_too_large",
                )
            if resp.status_code == 404:
                raise ProviderRequestRejectedError(
                    detail=(
                        f"The scanner model \"{payload.get('model', '')}\" was not "
                        "found. Choose an available model in Scanner Settings, or "
                        "ask an administrator to check the endpoint."
                    ),
                    reason="model_not_found",
                )
            if resp.status_code in OPENAI_TRANSIENT_STATUS_CODES:
                if attempt < max_attempts - 1:
                    await asyncio.sleep(2 ** attempt)
                    continue
                raise HTTPException(
                    status_code=503,
                    detail="The scanner provider is temporarily unavailable. Please try again shortly.",
                )
            if resp.is_error:
                if 400 <= resp.status_code < 500:
                    raise ProviderRequestRejectedError(
                        detail=f"The scanner provider rejected the request ({resp.status_code}).",
                    )
                raise HTTPException(
                    status_code=503,
                    detail="The scanner provider is temporarily unavailable. Please try again shortly.",
                )
            try:
                record_provider_scope_success(
                    scope, request_started_at=request_started_at
                )
            except Exception:
                # Rate-limit bookkeeping must never turn a valid provider response
                # into a failed scan. No endpoint, credential, or upstream text is
                # included in this diagnostic.
                logger.warning("Could not reset scanner provider rate-limit state")
            return resp
        except HTTPException:
            raise
        except httpx.RequestError as exc:
            last_error = exc
            if attempt < max_attempts - 1:
                await asyncio.sleep(2 ** attempt)
                continue
            raise HTTPException(
                status_code=503,
                detail="The scanner endpoint could not be reached. Check the connection and try again.",
            )

    raise HTTPException(status_code=500, detail=f"The scanner request failed: {last_error}")


def extract_openai_text(payload: dict) -> str:
    """Pull the assistant message out of a chat-completions response."""
    try:
        content = payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError("No message content in the scanner response") from exc

    if content is None:
        return ""
    # Not stripped here, to match the Gemini adapter: call sites decide.
    if isinstance(content, str):
        return content
    # Newer OpenAI-compatible servers may answer with a list of content parts
    # rather than a bare string. Returning that unchecked would fail later on
    # .strip() and surface as a 500.
    if isinstance(content, list):
        return "".join(
            part.get("text", "")
            for part in content
            if isinstance(part, dict)
        )
    raise ValueError(f"Unexpected message content type: {type(content).__name__}")


def anthropic_error(resp: httpx.Response) -> tuple[str, str, str]:
    """Return (error.type, error.details.error_code, error.message).

    The type and code are bounded machine-readable values. The message is
    provider prose: it is only ever inspected for classification and must never
    be copied into a detail or a log line.
    """
    try:
        payload = resp.json()
    except Exception:
        return "", "", ""
    error = payload.get("error") if isinstance(payload, dict) else None
    if not isinstance(error, dict):
        return "", "", ""
    safe = re.compile(r"[A-Za-z0-9_.-]{0,80}")
    error_type = str(error.get("type") or "")[:80]
    details = error.get("details")
    code = str(details.get("error_code") or "")[:80] if isinstance(details, dict) else ""
    message = error.get("message")
    return (
        error_type if safe.fullmatch(error_type) else "",
        code if safe.fullmatch(code) else "",
        message[:2000] if isinstance(message, str) else "",
    )


async def post_anthropic_messages(
    client: httpx.AsyncClient,
    api_key: str,
    payload: dict,
    *,
    max_attempts: int = 3,
) -> httpx.Response:
    """Call the Anthropic Messages API and normalize its errors for the shared queue."""
    import asyncio
    from services.provider_rate_limit import (
        ProviderScopeBlockedError,
        penalize_provider_scope,
        provider_scope_fingerprint,
        raise_if_provider_blocked,
        record_provider_scope_success,
    )

    billing_detail = (
        "The scanner provider has no usable billing quota. "
        "Check the provider account or choose another provider."
    )
    unavailable_detail = (
        "The scanner provider is temporarily unavailable. Please try again shortly."
    )
    last_error = None
    scope = provider_scope_fingerprint(ANTHROPIC, ANTHROPIC_MESSAGES_URL, api_key)
    for attempt in range(max_attempts):
        try:
            try:
                raise_if_provider_blocked(scope)
            except ProviderScopeBlockedError as exc:
                raise ProviderRateLimitError(
                    retry_after_seconds=exc.retry_after_seconds,
                    detail="The scanner provider is rate limited. Please try again shortly.",
                    reason=exc.reason,
                ) from None
            headers = {
                "x-api-key": api_key,
                "anthropic-version": ANTHROPIC_API_VERSION,
                "content-type": "application/json",
            }

            request_started_at = datetime.datetime.utcnow()
            resp = await client.post(ANTHROPIC_MESSAGES_URL, headers=headers, json=payload)

            if resp.status_code == 429:
                _error_type, error_code, _message = anthropic_error(resp)
                if error_code == "enforced_spend_limit_reached":
                    # A spend limit does not clear by waiting. Reported as a
                    # rate limit, the queue would retry it until the job expires.
                    raise ProviderRequestRejectedError(
                        detail=billing_detail, reason="billing"
                    )
                delay = penalize_provider_scope(
                    scope,
                    ANTHROPIC,
                    seconds=openai_retry_after_seconds(resp),
                    reason="rate_limit",
                )
                raise ProviderRateLimitError(
                    retry_after_seconds=delay,
                    detail="The scanner provider is rate limited. Please try again shortly.",
                )
            if resp.status_code == 402:
                raise ProviderRequestRejectedError(detail=billing_detail, reason="billing")
            if resp.status_code in {400, 409, 422}:
                _error_type, _error_code, message = anthropic_error(resp)
                # Prepaid balances and account-owner spend limits arrive as
                # HTTP 400. Inspect only the documented wording; never expose it.
                message_lower = message.lower()
                spend_limit = message_lower.startswith((
                    "you have reached your specified api usage limits",
                    "you have reached your specified workspace api usage limits",
                ))
                if resp.status_code == 400 and (
                    "credit balance" in message_lower or spend_limit
                ):
                    raise ProviderRequestRejectedError(
                        detail=billing_detail, reason="billing"
                    )
                raise ProviderRequestRejectedError(
                    detail=(
                        "The scanner provider rejected this request. The image or "
                        "model options may not be supported."
                    ),
                    reason="invalid_request",
                )
            if resp.status_code in {401, 403}:
                raise ProviderRequestRejectedError(
                    detail="The Anthropic API key was rejected. Please check it in Settings.",
                    reason="authentication",
                )
            if resp.status_code == 404:
                raise ProviderRequestRejectedError(
                    detail=(
                        f"The scanner model \"{payload.get('model', '')}\" was not "
                        "found. Choose an available model in Scanner Settings."
                    ),
                    reason="model_not_found",
                )
            if resp.status_code == 413:
                raise ProviderRequestRejectedError(
                    detail="The scanner provider rejected the request because it was too large.",
                    reason="request_too_large",
                )
            if resp.status_code in ANTHROPIC_TRANSIENT_STATUS_CODES:
                # Explicit provider instructions also stop shared queue retries,
                # not just the adapter's immediate backoff loop.
                if resp.headers.get("x-should-retry", "").strip().lower() == "false":
                    raise ProviderRequestRejectedError(
                        detail=(
                            "The scanner provider rejected this request and instructed "
                            "it not to be retried. Check the provider account or contact support."
                        ),
                        reason="provider_no_retry",
                    )
                if attempt < max_attempts - 1:
                    await asyncio.sleep(2 ** attempt)
                    continue
                raise HTTPException(status_code=503, detail=unavailable_detail)
            if resp.is_error:
                if 400 <= resp.status_code < 500:
                    raise ProviderRequestRejectedError(
                        detail=f"The scanner provider rejected the request ({resp.status_code}).",
                    )
                raise HTTPException(status_code=503, detail=unavailable_detail)
            try:
                record_provider_scope_success(
                    scope, request_started_at=request_started_at
                )
            except Exception:
                # Rate-limit bookkeeping must never turn a valid provider response
                # into a failed scan. No credential or upstream text is included
                # in this diagnostic.
                logger.warning("Could not reset scanner provider rate-limit state")
            return resp
        except HTTPException:
            raise
        except httpx.RequestError as exc:
            last_error = type(exc).__name__
            if attempt < max_attempts - 1:
                await asyncio.sleep(2 ** attempt)
                continue
            raise HTTPException(
                status_code=503,
                detail="The Anthropic API could not be reached. Check the connection and try again.",
            )

    raise HTTPException(status_code=500, detail=f"The scanner request failed: {last_error}")


def extract_anthropic_text(payload: dict) -> str:
    """Join the text blocks of a Messages API response.

    A reply with no text block, such as a refusal or an empty content list, is
    an empty answer rather than an error: call sites already handle a model that
    said nothing. Thinking and other non-text blocks are ignored.
    """
    if not isinstance(payload, dict):
        raise ValueError("Unexpected scanner response type")
    content = payload.get("content")
    if content is None:
        return ""
    if not isinstance(content, list):
        raise ValueError(f"Unexpected message content type: {type(content).__name__}")
    return "".join(
        block["text"]
        for block in content
        if isinstance(block, dict)
        and block.get("type") == "text"
        and isinstance(block.get("text"), str)
    )


class ScanProvider:
    """One provider's calling convention, so call sites stay provider-agnostic."""

    def __init__(self, name: str, chosen_model: str = ""):
        self.name = name
        # Resolved once, because the request payload needs it and generate_text
        # has no database session of its own.
        self._chosen_model = (chosen_model or "").strip()

    @property
    def is_gemini(self) -> bool:
        return self.name == GEMINI

    def model(self) -> str:
        return self._chosen_model or installation_model(self.name)

    def installation_model(self) -> str:
        """The model used when this user has not named one."""
        return installation_model(self.name)

    def credential(self, db: Session, user_id: int | None) -> str:
        from api.recognize import get_gemini_key

        if self.is_gemini:
            return get_gemini_key(db, user_id=user_id)
        if user_id is None:
            return ""
        row = (
            db.query(UserSetting)
            .filter(
                UserSetting.user_id == user_id,
                UserSetting.key == SCANNER_API_KEY_SETTINGS[self.name],
            )
            .first()
        )
        return ((row.value if row else "") or "").strip()

    def requires_credential(self) -> bool:
        if self.name in {GEMINI, ANTHROPIC}:
            return True
        return openai_requires_key()

    def missing_credential_message(self) -> str:
        if self.is_gemini:
            return "Kein Gemini API Key konfiguriert. Bitte in den Einstellungen eintragen."
        if self.name == ANTHROPIC:
            return "No Anthropic API key configured. Add one in Settings first."
        return "No OpenAI API key configured. Add one in Settings first."

    def rate_limit_scope(self, priority: str):
        """Gemini's queue priority scope, and nothing for other providers."""
        if self.is_gemini:
            from services.gemini_rate_limit import gemini_priority_scope

            return gemini_priority_scope(priority)
        return nullcontext()

    async def generate_text(
        self,
        client: httpx.AsyncClient,
        api_key: str,
        parts: list[dict],
        *,
        max_attempts: int = 3,
    ) -> tuple[str, dict | None]:
        """Run one multimodal request and return (text, usage).

        Usage is whatever the provider reports, or None. Callers record it for
        diagnostics and must not depend on its shape.
        """
        if self.is_gemini:
            from api.recognize import build_gemini_generate_url, post_gemini_generate

            response = await post_gemini_generate(
                client,
                # The chosen model has to reach the URL, or the request runs on
                # the installation model while diagnostics record the user's.
                build_gemini_generate_url(self.model()),
                api_key,
                {"contents": [{"parts": _gemini_parts(parts)}]},
                max_attempts=max_attempts,
            )
            payload = response.json()
            # Returned exactly as received. Upstream stripped at the extraction
            # and composite call sites but recorded visual verification
            # unstripped, so stripping here would change what Gemini writes into
            # diagnostics. Call sites strip where they always did.
            text = payload["candidates"][0]["content"]["parts"][0]["text"]
            return text, payload.get("usageMetadata")

        if self.name == ANTHROPIC:
            response = await post_anthropic_messages(
                client,
                api_key,
                {
                    "model": self.model(),
                    "max_tokens": ANTHROPIC_MAX_TOKENS,
                    "messages": [
                        {"role": "user", "content": _anthropic_content(parts)}
                    ],
                },
                max_attempts=max_attempts,
            )
            try:
                payload = response.json()
                return extract_anthropic_text(payload), payload.get("usage")
            except (ValueError, TypeError) as exc:
                # As with the OpenAI branch: a structurally incompatible
                # success will not heal through queue retries.
                raise HTTPException(
                    status_code=400,
                    detail="The Anthropic API returned an incompatible response.",
                ) from exc

        response = await post_openai_chat(
            client,
            openai_chat_completions_url(),
            api_key,
            {
                "model": self.model(),
                "messages": [{"role": "user", "content": _openai_content(parts)}],
            },
            max_attempts=max_attempts,
        )
        try:
            payload = response.json()
            return extract_openai_text(payload), payload.get("usage")
        except (ValueError, TypeError) as exc:
            # A structurally incompatible success will not heal through queue
            # retries. Classify it as a permanent configuration problem rather
            # than a transient 502 that can loop until the job expires.
            raise HTTPException(
                status_code=400,
                detail=(
                    "The scanner endpoint returned an incompatible response. "
                    "Check that it supports OpenAI Chat Completions."
                ),
            ) from exc


def get_provider(db: Session, user_id: int | None) -> ScanProvider:
    name = resolve_provider_name(db, user_id, require_enabled=True)
    model = resolve_model(db, user_id, name)
    if not model:
        raise HTTPException(
            status_code=400,
            detail="No valid scanner model is configured. Ask an administrator to check Scanner Settings.",
        )
    return ScanProvider(name, model)
