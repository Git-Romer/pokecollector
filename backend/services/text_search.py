"""Text search helpers for user-facing filters."""

from __future__ import annotations

import unicodedata

from sqlalchemy import case, func, literal, or_, select, text
from sqlalchemy.orm import Session

# Keep a small per-engine cache so PostgreSQL extension probing is cheap and so
# installs where CREATE EXTENSION is not permitted gracefully use the portable
# fallback instead of failing every search request.
_UNACCENT_AVAILABLE_BY_BIND: dict[int, bool] = {}

# Portable fallback used for SQLite tests and PostgreSQL installs where the
# unaccent extension cannot be enabled. Keep this deliberately small to avoid
# creating overly deep SQL expression trees on SQLite; PostgreSQL unaccent is
# still the full production path when available.
_LATIN_REPLACEMENTS = {
    "a": "áàâäãåÁÀÂÄÃÅ",
    "c": "çÇ",
    "e": "éèêëÉÈÊË",
    "i": "íìîïÍÌÎÏ",
    "n": "ñÑ",
    "o": "óòôöõøÓÒÔÖÕØ",
    "u": "úùûüÚÙÛÜ",
    "y": "ýÿÝŸ",
}


def normalize_search_term(value: str | None) -> str:
    """Normalize optional user input before building a substring search."""
    return str(value or "").strip()


def _escape_like(value: str) -> str:
    """Treat LIKE metacharacters in user input as literal characters."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# Kana voicing marks; NFKD separates them from the syllable they modify.
_KANA_VOICING_MARKS = frozenset("\u3099\u309a")


def _is_kana(character: str) -> bool:
    """True for a hiragana or katakana character.

    NFKD has already turned half-width kana into these full-width forms, so the
    half-width blocks need no separate case here.
    """
    return 0x3040 <= ord(character) <= 0x30FF


def strip_diacritics(value: str | None) -> str:
    """Return a case-folded, accent-insensitive representation of text.

    Accents are dropped for Latin text ("Pokémon" matches "Pokemon"), but a
    kana voicing mark is kept: it names a different syllable, so dropping it
    merges distinct card names (ガラル is not カラル, and バ is not パ) and stops
    a Japanese form marker from matching at all. The result is returned in NFC,
    so a kept mark is rejoined to its syllable rather than left decomposed.
    """
    if value is None:
        return ""
    normalized = unicodedata.normalize("NFKD", str(value))
    kept: list[str] = []
    for character in normalized:
        if not unicodedata.combining(character):
            kept.append(character)
        elif (
            character in _KANA_VOICING_MARKS
            and kept
            and _is_kana(kept[-1])
            and not unicodedata.combining(kept[-1])
        ):
            kept.append(character)
    return unicodedata.normalize("NFC", "".join(kept)).casefold()


def _portable_unaccent_expr(column):
    expr = func.lower(column)
    for replacement, characters in _LATIN_REPLACEMENTS.items():
        for character in characters:
            expr = func.replace(expr, character, replacement)
    return expr


def _portable_unaccent_value(value: str) -> str:
    """Mirror ``_portable_unaccent_expr`` without altering other scripts."""
    normalized = unicodedata.normalize("NFC", str(value)).casefold()
    for replacement, characters in _LATIN_REPLACEMENTS.items():
        for character in characters.casefold():
            normalized = normalized.replace(character, replacement)
    return normalized


def _postgres_unaccent_available(db: Session) -> bool:
    bind = db.get_bind()
    if bind.dialect.name != "postgresql":
        return False

    cache_key = id(bind)
    if cache_key in _UNACCENT_AVAILABLE_BY_BIND:
        return _UNACCENT_AVAILABLE_BY_BIND[cache_key]

    try:
        db.execute(text("SELECT unaccent('Pokégear')")).scalar()
        available = True
    except Exception:
        db.rollback()
        available = False

    _UNACCENT_AVAILABLE_BY_BIND[cache_key] = available
    return available


def accent_insensitive_contains(db: Session, column, value: str | None):
    """Build a SQL predicate for accent-insensitive substring search."""
    value = normalize_search_term(value)
    if not value:
        return None

    if _postgres_unaccent_available(db):
        pattern = f"%{_escape_like(value)}%"
        return func.unaccent(func.lower(column)).like(
            func.unaccent(func.lower(literal(pattern))),
            escape="\\",
        )

    normalized = _portable_unaccent_value(value)
    if not normalized:
        return None
    return _portable_unaccent_expr(column).like(f"%{_escape_like(normalized)}%", escape="\\")


def accent_insensitive_in(db: Session, column, values):
    """Build a SQL predicate matching any of these whole values."""
    if _postgres_unaccent_available(db):
        def fold(expr):
            return func.unaccent(func.lower(expr))
    else:
        fold = _portable_unaccent_expr
    return fold(column).in_([fold(literal(value)) for value in values])


def json_array_text_matches(db: Session, column, fields: tuple[str, ...], value: str):
    """Build a dialect-aware predicate for text fields in a JSON array."""
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        # json_array_elements rejects JSON null and scalar JSON values.
        array_value = case(
            (func.json_typeof(column) == "array", column),
            else_=func.json_build_array(),
        )
        elements = func.json_array_elements(array_value).table_valued("value").alias("json_element")
        text_fields = [elements.c.value.op("->>")(field) for field in fields]
    elif dialect == "sqlite":
        # json_each accepts JSON null, but guard it to mirror PostgreSQL semantics.
        array_value = case(
            (func.json_type(column) == "array", column),
            else_=func.json_array(),
        )
        elements = func.json_each(array_value).table_valued("value").alias("json_element")
        text_fields = [func.json_extract(elements.c.value, f"$.{field}") for field in fields]
    else:
        # Search uses SQLite and PostgreSQL; unsupported dialects simply yield no JSON matches.
        return False

    return select(1).select_from(elements).where(
        or_(*(accent_insensitive_contains(db, field, value) for field in text_fields))
    ).exists()
