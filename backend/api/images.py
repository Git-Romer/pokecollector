from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
import hashlib
import httpx
from pathlib import Path
from typing import Annotated, Callable
from urllib.parse import urljoin
from sqlalchemy import or_
from sqlalchemy.orm import Session

from database import get_db, release_idle_connection
from api.auth import get_current_user, oauth2_scheme
from models import Binder, BinderCard, Card, CardImageOverride, ImageCache, ProductPurchase, Set, Setting, User
from services.public_profile_feature import public_profiles_enabled
from services.card_image_overrides import override_cache_key
from services.card_visibility import get_configured_sync_languages, get_pinned_set_language_pairs
from services.image_url_security import validate_public_https_image_url
from services.product_images import (
    prepare_product_image_cache,
    product_image_cache_key,
    valid_product_image_token,
)
from services.tcgdex_languages import english_fallback_languages, strip_lang_suffix

router = APIRouter()

_client = httpx.Client(timeout=15, follow_redirects=True)
_custom_image_client = httpx.Client(timeout=10, follow_redirects=False)
_SET_FALLBACK_IMAGE = Path(__file__).resolve().parents[1] / "static" / "pokemon-logo.svg"
_MAX_CUSTOM_IMAGE_BYTES = 8 * 1024 * 1024
_MAX_CUSTOM_IMAGE_REDIRECTS = 3
_ALLOWED_CUSTOM_IMAGE_TYPES = {
    "image/avif",
    "image/gif",
    "image/jpeg",
    "image/png",
    "image/webp",
}


def _setting_enabled(db: Session, key: str, default: bool = True) -> bool:
    row = db.query(Setting).filter(Setting.key == key).first()
    if row is None:
        return default
    return str(row.value).lower() in {"true", "1", "yes", "on"}


def _other_lang(lang: str | None) -> str | None:
    fallback_order = english_fallback_languages(lang)
    return fallback_order[0] if fallback_order else None


def _card_back_response():
    # Keep using the frontend's existing placeholder artwork. The backend only
    # changes the missing-image response behavior; it must not replace the
    # placeholder image data/design.
    return RedirectResponse(
        url="/cardback.jpg",
        status_code=307,
        headers={"Cache-Control": "no-store"},
    )


def _set_fallback_response():
    # Serve a bundled Pokémon-style wordmark when TCGdex has no set logo/symbol
    # or the upstream image cannot be fetched. Serving it from the API keeps the
    # fallback independent from frontend static-asset routing.
    return FileResponse(
        _SET_FALLBACK_IMAGE,
        media_type="image/svg+xml",
        headers={"Cache-Control": "no-store"},
    )


def _is_globally_visible_card_image(db: Session, card: Card) -> bool:
    if getattr(card, "is_custom", False):
        return False
    card_lang = card.lang or "en"
    if card_lang in set(get_configured_sync_languages(db)):
        return True
    return (card.set_id, card_lang) in get_pinned_set_language_pairs(db)


def _is_explicitly_public_custom_image(db: Session, card: Card) -> bool:
    # Match the existing public collection-binder opt-ins, not UUID secrecy.
    # Recheck on every request so withdrawing a profile/binder takes effect
    # before cached bytes or a conditional 304 can be served.
    if not public_profiles_enabled(db):
        return False
    return db.query(BinderCard.id).join(
        Binder, Binder.id == BinderCard.binder_id,
    ).join(User, User.id == Binder.user_id).filter(
        BinderCard.card_id == card.id,
        Binder.is_public.is_(True),
        Binder.binder_type == 'collection',
        User.is_active.is_(True),
        User.is_profile_public.is_(True),
        User.public_handle.isnot(None),
        User.public_handle != '',
        or_(Binder.user_id == card.custom_owner_id, bool(card.is_shared_template)),
    ).first() is not None


def _is_globally_visible_set_image(db: Session, card_set: Set) -> bool:
    set_lang = card_set.lang or "en"
    if set_lang in set(get_configured_sync_languages(db)):
        return True
    tcg_set_id = card_set.tcg_set_id or strip_lang_suffix(card_set.id)[0]
    return (tcg_set_id, set_lang) in get_pinned_set_language_pairs(db)


def _get_or_fetch(db: Session, key: str, url: str) -> tuple[bytes, str]:
    from services.card_artwork import CardArtworkError, get_or_fetch_card_image

    try:
        return get_or_fetch_card_image(db, key, url, client=_client)
    except CardArtworkError as exc:
        raise HTTPException(status_code=502, detail="Failed to fetch image from upstream") from exc


def _content_type_allowed(content_type: str | None, allowed: set[str] | None) -> bool:
    base = (content_type or "").split(";", 1)[0].strip().lower()
    if allowed is None:
        return base.startswith("image/")
    return base in allowed


def _get_or_fetch_custom_image(
    db: Session,
    key: str,
    url: str,
    before_cache: Callable[[], bool] | None = None,
    allowed_content_types: set[str] | None = None,
) -> tuple[bytes, str]:
    cached = db.query(ImageCache).filter(ImageCache.image_key == key).first()
    if cached:
        if _content_type_allowed(cached.content_type, allowed_content_types):
            return cached.data, cached.content_type
        # A blob stored before this key enforced an allowlist (for example an
        # SVG catalogue fallback) must not be served from cache. Drop it and
        # fetch again under the current rule; if that also fails the caller
        # falls back to the card back.
        db.delete(cached)
        db.commit()

    current_url = validate_public_https_image_url(url)
    # No connection is held through the fetch.
    release_idle_connection(db)
    for _ in range(_MAX_CUSTOM_IMAGE_REDIRECTS + 1):
        chunks: list[bytes] = []
        total = 0
        try:
            with _custom_image_client.stream("GET", current_url) as resp:
                if resp.is_redirect:
                    location = resp.headers.get("location")
                    if not location:
                        raise HTTPException(status_code=502, detail="Invalid custom image redirect")
                    current_url = validate_public_https_image_url(urljoin(current_url, location))
                    continue

                resp.raise_for_status()
                content_type = resp.headers.get("content-type", "image/webp").split(";", 1)[0].strip().lower()
                if not _content_type_allowed(content_type, allowed_content_types):
                    raise HTTPException(status_code=502, detail="Custom image URL returned an unsupported image type")

                content_length = resp.headers.get("content-length")
                if content_length and int(content_length) > _MAX_CUSTOM_IMAGE_BYTES:
                    raise HTTPException(status_code=502, detail="Custom image is too large")

                for chunk in resp.iter_bytes():
                    total += len(chunk)
                    if total > _MAX_CUSTOM_IMAGE_BYTES:
                        raise HTTPException(status_code=502, detail="Custom image is too large")
                    chunks.append(chunk)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=502, detail="Failed to fetch custom image") from exc

        data = b"".join(chunks)
        if before_cache is not None and not before_cache():
            return data, content_type
        entry = ImageCache(image_key=key, data=data, content_type=content_type)
        db.add(entry)
        try:
            db.commit()
        except Exception:
            db.rollback()
            cached = db.query(ImageCache).filter(ImageCache.image_key == key).first()
            if cached:
                if _content_type_allowed(cached.content_type, allowed_content_types):
                    return cached.data, cached.content_type
                # A racing writer stored a type this caller may not serve; drop
                # it rather than return it.
                db.delete(cached)
                db.commit()
            raise
        return data, content_type

    raise HTTPException(status_code=502, detail="Custom image redirected too many times")


def _if_none_match_matches(header_value: str | None, etag: str) -> bool:
    if not header_value:
        return False
    target = etag[1:-1]
    for candidate in header_value.split(","):
        candidate = candidate.strip()
        if candidate == "*":
            return True
        if candidate.startswith("W/"):
            candidate = candidate[2:].strip()
        if candidate.startswith('"') and candidate.endswith('"') and candidate[1:-1] == target:
            return True
    return False


def _image_response(
    data: bytes,
    content_type: str,
    request: Request | None,
    cache_control: str,
    custom_artwork: bool = False,
):
    # These routes are mutable. Validate the actual bytes, not merely the source
    # URL: clearing/refilling the image cache can replace artwork at the same URL.
    etag = f'"{hashlib.sha256(data).hexdigest()}"'
    headers = {
        "ETag": etag,
        "Cache-Control": cache_control,
        "X-Content-Type-Options": "nosniff",
    }
    if custom_artwork:
        # A manual image is served from this origin. If a browser opens the URL
        # directly as a document, sandbox the response so the bytes cannot run
        # script; `<img>` rendering is unaffected.
        headers["Content-Security-Policy"] = "sandbox"
    if request is not None and _if_none_match_matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=headers)
    return Response(content=data, media_type=content_type, headers=headers)


# Image bodies can take a while to reach a phone. These routes' sessions use
# scope="function": closed when the route returns, before the bytes are sent,
# rather than holding a pooled connection for the whole transfer.
@router.get("/card/{card_id}/fingerprint")
def get_card_image_fingerprint(
    card_id: str,
    request: Request,
    db: Session = Depends(get_db, scope="function"),
):
    """Identify the exact official large-image bytes served by the image proxy."""
    card = db.query(Card).filter(Card.id == card_id).first()
    if (
        not card
        or not _is_globally_visible_card_image(db, card)
        or getattr(card, "is_custom", False)
        or not card.tcg_card_id
        or not card.lang
        or card.image_source_lang is not None
        or not card.images_large
    ):
        raise HTTPException(status_code=404, detail="Card not found")

    # Read before the fetch: _get_or_fetch commits its cache write, and an
    # expired card would re-query a row that may no longer exist.
    tcg_card_id = card.tcg_card_id
    card_lang = card.lang
    url = card.images_large
    url_hash = hashlib.sha1(url.encode("utf-8")).hexdigest()
    cache_key = f"card:{card_id}:large:{url_hash}"
    data, _content_type = _get_or_fetch(db, cache_key, url)
    digest = hashlib.sha256(data).hexdigest()
    etag = f'"{digest}"'
    headers = {
        "ETag": etag,
        "Cache-Control": "public, max-age=0, must-revalidate",
        "X-Content-Type-Options": "nosniff",
    }

    if _if_none_match_matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=headers)

    return JSONResponse(
        content={"tcgCardId": tcg_card_id, "language": card_lang, "sha256": digest},
        headers=headers,
    )


@router.get("/card/{card_id}/{size}")
def get_card_image(
    card_id: str,
    size: str,
    request: Request = None,
    db: Session = Depends(get_db, scope="function"),
    token: Annotated[str | None, Depends(oauth2_scheme)] = None,
):
    if size not in ("small", "large"):
        raise HTTPException(status_code=400, detail="size must be small or large")

    card = db.query(Card).filter(Card.id == card_id).first()
    if not card:
        raise HTTPException(status_code=404, detail="Card not found")
    if card.is_custom:
        # Authorize before cache reads, upstream fetches, fallbacks and 304s.
        # Image clients use the same bearer token as the rest of the API.
        if not _is_explicitly_public_custom_image(db, card):
            user = get_current_user(token=token or '', db=db)
            if card.custom_owner_id != user.id and not card.is_shared_template:
                raise HTTPException(status_code=404, detail="Card not found")
    elif not _is_globally_visible_card_image(db, card):
        raise HTTPException(status_code=404, detail="Card not found")

    requested_url = card.images_small if size == "small" else card.images_large
    alternate_api_url = card.images_large if size == "small" else card.images_small
    # Manual image URLs are temporary fallbacks only. If any API image is
    # available, prefer that API image over the custom URL.
    url = requested_url or alternate_api_url or card.custom_image_url
    if not url:
        return _card_back_response()

    url_hash = hashlib.sha1(url.encode("utf-8")).hexdigest()
    is_custom_artwork = bool(card.is_custom or (card.custom_image_url and url == card.custom_image_url))
    cache_control = (
        "private, no-store"
        if is_custom_artwork
        else "public, max-age=0, s-maxage=60, must-revalidate"
    )

    try:
        if card.is_custom:
            data, content_type = _get_or_fetch_custom_image(
                db,
                f"card:{card_id}:{size}:manual:{url_hash}",
                url,
                allowed_content_types=_ALLOWED_CUSTOM_IMAGE_TYPES,
            )
        elif card.custom_image_url and url == card.custom_image_url:
            data, content_type = _get_or_fetch_custom_image(
                db,
                f"card:{card_id}:{size}:custom",
                url,
                # A catalogue-card fallback is also manually supplied artwork,
                # so it accepts the same raster types as a custom card.
                allowed_content_types=_ALLOWED_CUSTOM_IMAGE_TYPES,
            )
        else:
            data, content_type = _get_or_fetch(db, f"card:{card_id}:{size}:{url_hash}", url)
    except (HTTPException, ValueError):
        return _card_back_response()
    return _image_response(data, content_type, request, cache_control, custom_artwork=is_custom_artwork)


@router.get("/card-override/{override_id}")
def get_card_override_image(
    override_id: str,
    request: Request = None,
    db: Session = Depends(get_db),
):
    """Serve one trainer's manual image fallback through its unguessable id.

    The path is only returned in that owner's authenticated card payloads, so
    an ``<img>`` element can load the image without a bearer token. The id is a
    random UUID: possession of the URL is the capability, and public or shared
    views never receive it.
    """
    override = db.query(CardImageOverride).filter(CardImageOverride.id == override_id).first()
    if not override:
        raise HTTPException(status_code=404, detail="Image not found")

    try:
        data, content_type = _get_or_fetch_custom_image(
            db,
            override_cache_key(override.id, override.url),
            override.url,
            allowed_content_types=_ALLOWED_CUSTOM_IMAGE_TYPES,
        )
    except (HTTPException, ValueError):
        return _card_back_response()
    return _image_response(data, content_type, request, "private, no-cache")


@router.get("/set/{set_id}/{image_type}")
def get_set_image(
    set_id: str,
    image_type: str,
    request: Request = None,
    db: Session = Depends(get_db, scope="function"),
):
    if image_type not in ("logo", "symbol"):
        raise HTTPException(status_code=400, detail="image_type must be logo or symbol")

    card_set = db.query(Set).filter(Set.id == set_id).first()
    if not card_set:
        raise HTTPException(status_code=404, detail="Set not found")
    if not _is_globally_visible_set_image(db, card_set):
        raise HTTPException(status_code=404, detail="Set not found")

    url = card_set.images_logo if image_type == "logo" else card_set.images_symbol
    cache_key = f"set:{set_id}:{image_type}"

    if not url and _setting_enabled(db, "cross_language_image_fallback", True):
        fallback_lang = _other_lang(card_set.lang)
        tcg_set_id = card_set.tcg_set_id or strip_lang_suffix(card_set.id)[0]
        if fallback_lang:
            sibling = db.query(Set).filter(
                Set.tcg_set_id == tcg_set_id,
                Set.lang == fallback_lang,
            ).first()
            if sibling:
                url = sibling.images_logo if image_type == "logo" else sibling.images_symbol
                cache_key = f"set:{set_id}:{image_type}:fallback:{fallback_lang}"

    if not url:
        return _set_fallback_response()

    # A corrected logo URL must not reuse a blob fetched for the previous URL.
    url_hash = hashlib.sha1(url.encode("utf-8")).hexdigest()
    cache_key = f"{cache_key}:{url_hash}"

    try:
        data, content_type = _get_or_fetch(db, cache_key, url)
    except HTTPException as exc:
        if exc.status_code == 502:
            return _set_fallback_response()
        raise
    return _image_response(
        data, content_type, request,
        "public, max-age=0, s-maxage=60, must-revalidate",
    )


@router.get("/product/{product_id}")
def get_product_image(
    product_id: int,
    token: str = Query(default="", max_length=128),
    db: Session = Depends(get_db, scope="function"),
):
    """Proxy a manually supplied product image without exposing its source URL."""
    product = db.query(ProductPurchase).filter(ProductPurchase.id == product_id).first()
    if (
        not product
        or not product.image_url
        or not valid_product_image_token(product.id, product.user_id, product.image_url, token)
    ):
        return _card_back_response()

    # Read before the fetch: _get_or_fetch_custom_image commits its cache
    # write, and an expired product would re-query a row that may be gone.
    image_url = product.image_url
    try:
        data, content_type = _get_or_fetch_custom_image(
            db,
            product_image_cache_key(image_url),
            image_url,
            before_cache=lambda: prepare_product_image_cache(db, image_url),
            allowed_content_types=_ALLOWED_CUSTOM_IMAGE_TYPES,
        )
    except (HTTPException, ValueError):
        return _card_back_response()
    return Response(
        content=data,
        media_type=content_type,
        headers={
            "Cache-Control": "private, no-cache",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
        },
    )
