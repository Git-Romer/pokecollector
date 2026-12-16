"""Viewer-scoped image overrides for catalogue cards without official artwork.

A ``CardImageOverride`` belongs to one trainer. The shared
``Card.custom_image_url`` is an installation-wide fallback that only
administrators may change, and stays untouched by these helpers.

Payloads return the override's source URL and authenticated same-origin proxy
path only to its owner. Public views never receive either field.
"""

from __future__ import annotations

import hashlib
from typing import Iterable

from sqlalchemy.orm import Session

from models import Card, CardImageOverride, ImageCache

IMAGE_OVERRIDE_PATH_PREFIX = "/api/images/card-override"


def override_proxy_path(override_id: str, url: str) -> str:
    revision = hashlib.sha256(url.encode()).hexdigest()[:16]
    return f"{IMAGE_OVERRIDE_PATH_PREFIX}/{override_id}?v={revision}"


def overrides_for_cards(
    db: Session,
    user_id: int | None,
    cards: Iterable[Card | None],
) -> dict[str, CardImageOverride]:
    """Load one user's overrides for a page of cards in a single query."""
    if user_id is None:
        return {}
    card_ids = {
        card.id
        for card in cards
        if card is not None and not getattr(card, "is_custom", False)
    }
    if not card_ids:
        return {}
    rows = db.query(CardImageOverride).filter(
        CardImageOverride.user_id == user_id,
        CardImageOverride.card_id.in_(card_ids),
    ).all()
    return {row.card_id: row for row in rows}


def override_cache_key(override_id: str, url: str) -> str:
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()
    return f"card-override:{override_id}:{digest}"


def clear_cached_override_images(db: Session, override_id: str) -> None:
    """Drop cached bytes for one override after its URL changes or it is removed."""
    db.query(ImageCache).filter(
        ImageCache.image_key.like(f"card-override:{override_id}:%")
    ).delete(synchronize_session=False)


def override_for_card(db: Session, user_id: int | None, card: Card | None) -> CardImageOverride | None:
    if user_id is None or card is None or getattr(card, "is_custom", False):
        return None
    return db.query(CardImageOverride).filter(
        CardImageOverride.user_id == user_id,
        CardImageOverride.card_id == card.id,
    ).first()


def decorate_cards_with_overrides(
    db: Session,
    user_id: int | None,
    cards: Iterable[Card | None],
) -> dict[str, CardImageOverride]:
    """Attach viewer-scoped image fields to ORM cards for schema serialisation.

    ``CardBase`` reads these transient attributes when it serialises a ``Card``.
    The persisted shared ``custom_image_url`` column is never modified here.
    """
    card_list = [card for card in cards if card is not None]
    overrides = overrides_for_cards(db, user_id, card_list)
    for card in card_list:
        override = overrides.get(card.id)
        card.custom_image_url_override = override.url if override else None
        card.custom_image_proxy_url = (
            override_proxy_path(override.id, override.url) if override else None
        )
    return overrides
