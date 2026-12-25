"""One order and one set of names for card rarities.

The catalogue stores each rarity as its source wrote it, so the same rarity can
appear under several names: older and newer English wording, or German and
French text. Filters, sorts and statistics go through this module to treat
those names as one.
"""

from __future__ import annotations

from sqlalchemy import case, func

from services.text_search import accent_insensitive_in

# Most common to rarest, by published pack odds where rarities share a set.
# Eras are interleaved by their nearest equivalent. Pokémon TCG Pocket ranks by
# symbol, so Four Diamond stays below One Star although One Star is pulled more.
RARITY_ORDER = (
    "Common", "One Diamond",
    "Uncommon", "Two Diamond",
    "Rare", "Three Diamond", "Pikachu Rare",
    "Promo", "Classic Collection",
    "Holo Rare", "Rare PRIME", "Rare Holo LV.X", "LEGEND", "Shiny rare",
    "Holo Rare V", "Shiny rare V", "Shiny rare VMAX", "Holo Rare VSTAR", "Holo Rare VMAX",
    "Double rare", "Four Diamond", "Triple Rare",
    "Amazing Rare", "Radiant Rare",
    "Rare Shining",
    "Character Rare", "Character Super Rare", "Full Art Trainer",
    "One Star", "One Shiny",
    "Shiny Ultra Rare", "Illustration rare", "Ultra Rare",
    "ACE SPEC Rare", "Mega Attack Rare", "Two Star", "Two Shiny",
    "Secret Rare", "Special illustration rare", "Three Star",
    "Hyper rare", "Futuristic Rare", "Mega Hyper Rare", "Black White Rare",
    "RGB Rare", "Crown",
)

# Other names found in the catalogue, matched by comparing the same card across
# languages. "Rare Ultra" and "Rare Secret" are names older saved links use.
_OTHER_NAMES = {
    "Common": ("Häufig",),
    "Uncommon": ("Ungewöhnlich",),
    "Rare": ("Selten",),
    "Holo Rare": ("Rare Holo", "Holografisch Selten"),
    "Holo Rare V": ("Holografisch Selten V",),
    "Holo Rare VSTAR": ("Holografisch Selten VSTAR",),
    "Holo Rare VMAX": ("Holografisch Selten VMAX",),
    "Double rare": ("Doppelselten",),
    "ACE SPEC Rare": ("ASS-KLASSE",),
    "Amazing Rare": ("Atemberaubend",),
    "Radiant Rare": ("Selten, Strahlend",),
    "Full Art Trainer": ("Vollkunsttrainer",),
    "Ultra Rare": ("Rare Ultra", "Ultra Selten"),
    "Shiny Ultra Rare": ("ultraselten, Schillernd",),
    "Illustration rare": ("Selten, Illustration",),
    "Secret Rare": ("Rare Secret", "Versteckt Selten"),
    "Special illustration rare": ("Selten, besondere Illustration",),
    "Hyper rare": ("Hyperselten",),
    "Mega Hyper Rare": ("Mega Hyper Selten",),
    "Black White Rare": ("Schwarz-Weiß Selten",),
    "One Diamond": ("Une Diamant",),
    "Two Diamond": ("deux Diamant",),
    "Three Diamond": ("Trois Diamant",),
    "Four Diamond": ("Quatre Diamant",),
    "One Star": ("Une Étoile",),
    "Two Star": ("deux Étoiles",),
    "Three Star": ("Trois Étoiles",),
    "One Shiny": ("Un Chromatique",),
    "Two Shiny": ("Deux Chromatique",),
    "Crown": ("Couronne",),
}
# The source's own way of saying that a card has no rarity.
_NO_RARITY = frozenset({"none", "keine"})

_CANONICAL = {name.lower(): name for name in RARITY_ORDER}
_CANONICAL.update({
    other.lower(): name for name, others in _OTHER_NAMES.items() for other in others
})
_RANK = {name: rank for rank, name in enumerate(RARITY_ORDER)}


def canonical_rarity(value: str | None) -> str | None:
    """The shared name for a stored rarity, or None when the card has none.

    A name this module does not know is returned as it is.
    """
    text = str(value or "").strip()
    if not text or text.lower() in _NO_RARITY:
        return None
    return _CANONICAL.get(text.lower(), text)


def rarity_rank(value: str | None) -> int | None:
    """Position from common to rare; None when missing or unknown."""
    return _RANK.get(canonical_rarity(value))


def sort_rarities(values) -> list[str]:
    """Names from common to rare, with unknown ones last."""
    return sorted(values, key=lambda value: (
        rarity_rank(value) is None, rarity_rank(value) or 0, value.casefold(),
    ))


def rarity_matches(db, column, value: str):
    """SQL predicate for cards of exactly this rarity, under any of its names."""
    name = canonical_rarity(value) or value
    return accent_insensitive_in(db, column, (name, *_OTHER_NAMES.get(name, ())))


def rarity_order_by(column, descending: bool = False) -> tuple:
    """SQL ordering by rarity. Missing and unknown rarities are always last."""
    rank = case(
        {name: _RANK[canonical] for name, canonical in _CANONICAL.items()},
        value=func.lower(column), else_=None,
    )
    return rank.is_(None), rank.desc() if descending else rank.asc()
