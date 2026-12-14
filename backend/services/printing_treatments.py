"""Global tag meanings; per-card availability belongs to the publisher API.

Do not add card-ID allowlists or bundled asset fingerprints here. See
``docs/HOLO_EFFECT_SELECTION.md`` for the normative selection contract.
"""

PREFIX = "@holo/"
TREATMENTS = {
    "cosmos": {"name": "Holo · Cosmos", "foil_profile": "cosmos"},
    "striped": {"name": "Holo · Striped", "foil_profile": "swholo"},
    "reverse-standard": {"name": "Reverse Holo · Standard", "foil_profile": "reverse"},
}
# Other existing renderer types use their global profile key, never a card ID.
_PROFILE_NAMES = {
    "amazing": "Amazing Rare", "radiant": "Radiant", "sunpillar": "V",
    "vfullart": "Full Art V", "vmax": "VMAX", "vstar": "VSTAR",
    "trainerfullart": "Full Art Trainer", "rainbow": "Rainbow",
    "rainbowalt": "Rainbow Alternate", "swsecret": "Secret Rare",
    "trainer-gallery": "Trainer Gallery", "trainer-gallery-v": "Trainer Gallery V",
    "trainer-gallery-vmax": "Trainer Gallery VMAX",
    "trainer-gallery-secret": "Trainer Gallery Secret",
    "shinyrare": "Shiny Rare", "shinyv": "Shiny V", "shinyvmax": "Shiny VMAX",
}
TREATMENTS.update({key: {"name": f"Holo · {name}", "foil_profile": key}
                   for key, name in _PROFILE_NAMES.items()})


def _catalogue(*, strict=False):
    from services.holo_catalogue import published_catalogue, CatalogueUnavailable
    try:
        return published_catalogue.entries(strict=strict)
    except CatalogueUnavailable as exc:
        from fastapi import HTTPException
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def treatment_options(card_id, lang, variant, *, strict=False):
    """Offer only supported types published for this exact API identity."""
    card_id = str(card_id or "").removesuffix(f"_{lang}")
    finish = {"Holo": "holo", "Reverse Holo": "reverse"}.get(variant)
    if not card_id or lang not in {"en", "de"} or finish is None:
        return []
    rows = _catalogue(strict=strict)
    profiles = (rows.profiles_for(card_id, lang, finish) if hasattr(rows, 'profiles_for') else
                {row["foilProfile"] for row in rows
                 if (row["cardId"], row["language"], row["finish"]) == (card_id, lang, finish)})
    return [dict(key=key, value=PREFIX + key, **info)
            for key, info in TREATMENTS.items() if info["foil_profile"] in profiles]


def treatment_key(value):
    return value[len(PREFIX):] if isinstance(value, str) and value.startswith(PREFIX) else None


def treatment_label(value):
    key = treatment_key(value)
    return TREATMENTS[key]["name"] if key in TREATMENTS else value


def validate_treatments(values, card_id, lang, variant):
    keys = [treatment_key(value) for value in (values or []) if treatment_key(value) is not None]
    if len(set(keys)) > 1:
        raise ValueError("Only one effect-mapped printing detail can be selected per entry.")
    if not keys:
        return
    allowed = {option["key"] for option in treatment_options(card_id, lang, variant, strict=True)}
    if any(key not in allowed for key in keys):
        raise ValueError("This effect-mapped printing detail is not available for this card, language and finish.")


def printing_effect_for(item):
    """Return a global selection hint, not a second publisher asset catalogue.

    This must not perform network I/O during ORM serialization. Availability and
    asset fingerprints are resolved from the publisher by the effect consumer.
    Existing stored tags are preserved if an effect is withdrawn or unavailable.
    """
    selected = {tag.effect_key for tag in item.printing_detail_tags if tag.effect_key}
    if len(selected) != 1:
        return None
    key = next(iter(selected))
    info = TREATMENTS.get(key)
    if info is None or item.variant not in {"Holo", "Reverse Holo"}:
        return None
    return dict(info, key=key, value=PREFIX + key, card_id=item.card_id,
                language=item.lang, variant=item.variant)
