"""Optional UK prices in pounds from WhatTrack, shown beside the stored prices.

Off until a user adds a personal API key in Settings. A price is looked up when that
user opens a card and is kept in memory only: it never enters the shared ``cards``
table, the price history, or any collection value.
"""

from __future__ import annotations

import re
import threading
import time
import unicodedata
from collections import OrderedDict
from typing import Any

import httpx

from services.tcgdex_languages import normalize_tcgdex_language

WHATTRACK_KEY_SETTING = "whattrack_api_key"
WHATTRACK_BASE_URL = "https://api.whattrack.io/v2"
WHATTRACK_KEY_HELP_URL = "https://whattrack.io/api/"

KEY_PATTERN = re.compile(r"[A-Za-z0-9_-]{8,200}")
LANGUAGES = {"en": "en", "ja": "ja", "ko": "ko", "zh-cn": "zh-Hans", "zh-tw": "zh-Hant"}
# WhatTrack's finishes under the variant names used in this app. Anything else, such as
# a special pattern, has no counterpart here and is left out.
VARIANTS = {
    "normal": "Normal",
    "holo": "Holo",
    "reverse_holo": "Reverse Holo",
    "first_edition": "First Edition",
    "first_edition_holo": "First Edition",
}
BASES = {"uk_sales", "estimate"}

# The free plan allows 100 requests a day and its prices are a day old, so asking
# again sooner would only spend the allowance.
PRICE_TTL_SECONDS = 12 * 60 * 60
SETS_TTL_SECONDS = 24 * 60 * 60
MAX_CACHED_PRICES = 5000
PAGE_SIZE = 50
MAX_CARDS_PER_LOOKUP = 500
MAX_PAUSE_SECONDS = 24 * 60 * 60

_lock = threading.Lock()
_prices: OrderedDict[tuple[int, str], tuple[float, dict]] = OrderedDict()
_paused_until: dict[int, float] = {}
_sets: tuple[float, list[dict]] | None = None


class WhatTrackError(Exception):
    """A lookup that failed. ``reason`` is safe to return to the user."""

    def __init__(self, reason: str, retry_after: int | None = None):
        super().__init__(reason)
        self.reason = reason
        self.retry_after = retry_after


def is_plausible_key(value: Any) -> bool:
    return bool(KEY_PATTERN.fullmatch(str(value or "").strip()))


def _retry_after_seconds(response: httpx.Response) -> int:
    try:
        seconds = int(response.headers.get("retry-after", ""))
    except ValueError:
        seconds = 60
    return min(max(seconds, 1), MAX_PAUSE_SECONDS)


def _get(api_key: str, path: str, params: dict | None = None) -> dict:
    try:
        with httpx.Client(timeout=10.0, follow_redirects=False) as client:
            response = client.get(
                f"{WHATTRACK_BASE_URL}{path}",
                params=params,
                headers={"Authorization": f"Bearer {api_key}"},
            )
    except httpx.HTTPError:
        raise WhatTrackError("unavailable") from None
    if response.status_code == 401:
        raise WhatTrackError("invalid_key")
    if response.status_code == 429:
        raise WhatTrackError("limit_reached", _retry_after_seconds(response))
    if response.status_code != 200:
        raise WhatTrackError("unavailable")
    try:
        payload = response.json()
    except ValueError:
        raise WhatTrackError("unavailable") from None
    if not isinstance(payload, dict):
        raise WhatTrackError("unavailable")
    return payload


def verify_key(api_key: str) -> None:
    """Raise unless WhatTrack accepts the key. This call does not count as a request."""
    _get(api_key, "/usage")


def _fold(value: Any) -> str:
    decomposed = unicodedata.normalize("NFD", str(value or ""))
    return re.sub("[\u0300-\u036f]", "", decomposed).lower()


def _code_key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", _fold(value))


def _set_name_key(value: Any) -> str:
    """'HS\u2014Undaunted' and 'Undaunted' are one set."""
    return _code_key(re.sub("^HS\\s*[\u2014\u2013-]\\s*", "", str(value or "")))


def _number_key(value: Any) -> str:
    """'004/165' and '4', 'TG01' and 'tg1' are one number; '28a' is not 28."""
    number = re.sub(r"[\s_.#-]+", "", _fold(value).split("/")[0])
    number = re.sub(r"^0+(?=\d)", "", number)
    return re.sub(r"([a-z])0+(?=\d)", r"\1", number)


def _search_numbers(value: Any) -> list[str]:
    """What to search for: 138 for '0138', and both 'BW04' and 'bw4', as either is in use."""
    printed = str(value or "").split("/")[0].strip()
    short = _number_key(printed)
    return [short] if printed.isdigit() else list(dict.fromkeys(n for n in (printed, short) if n))


def _name_key(value: Any) -> str:
    """A name in any script without case, accents, punctuation, or a trailing number."""
    name = re.sub("[\u2606\u2605]", " Star", str(value or ""))
    name = re.sub(r"\s-\s[a-z]*\d+(/[a-z]*\d+)?$", "", name, flags=re.IGNORECASE)
    return "".join(char for char in _fold(name) if unicodedata.category(char)[0] in "LMNS")


def find_set(card, card_set, sets: list[dict]) -> dict | None:
    """Return WhatTrack's set for this card, or None unless exactly one fits."""
    language = LANGUAGES.get(normalize_tcgdex_language(card.lang))
    candidates = [item for item in sets if language and item.get("lang") == language]
    if language != "en":
        # TCGdex's set id is the printed code here. Names cannot be compared, because
        # WhatTrack writes them in English.
        key = _code_key(card.set_id)
        matches = [item for item in candidates if key and _code_key(item.get("code")) == key]
        # Parts of one printed set share its code, and the number settles the card.
        return {"code": matches[0]["code"], "name": None} if matches else None
    for field, to_key, value in (
        ("name", _set_name_key, getattr(card_set, "name", None)),
        ("code", _code_key, getattr(card_set, "abbreviation", None)),
    ):
        key = to_key(value)
        matches = [item for item in candidates if key and to_key(item.get(field)) == key]
        if matches:
            return {"code": matches[0]["code"], "name": matches[0]["name"]} if len(matches) == 1 else None
    return None


def find_card(card, cards: list[dict]) -> dict | None:
    """Return the one card with this number and name. No price is better than a wrong one.

    ``variant`` marks a special print under the card's own number, such as a stamp.
    """
    number, name = _number_key(card.number), _name_key(card.name)
    if not number or not name:
        return None
    matches = [
        item for item in cards
        if not item.get("variant")
        and _number_key(item.get("number")) == number
        and name in {_name_key(item.get("name")), _name_key(item.get("name_local"))}
    ]
    return matches[0] if len(matches) == 1 else None


def ungraded_prices(item: dict) -> list[dict]:
    """Return at most one ungraded price in pounds for each variant."""
    found: dict[str, list[dict]] = {}
    for price in item.get("prices") or []:
        variant = VARIANTS.get(price.get("finish"))
        pence = price.get("price")
        if (
            price.get("grader")
            or variant is None
            or price.get("basis") not in BASES
            or isinstance(pence, bool)
            or not isinstance(pence, (int, float))
            or pence <= 0
        ):
            continue
        found.setdefault(variant, []).append({
            "variant": variant, "amount": pence / 100, "basis": price["basis"],
        })
    # Two first editions of one card: which one a copy is cannot be told here.
    return [prices[0] for prices in found.values() if len(prices) == 1]


def _known_sets(api_key: str) -> list[dict]:
    global _sets
    with _lock:
        if _sets and _sets[0] > time.monotonic():
            return _sets[1]
    sets = _get(api_key, "/sets", {"game": "pokemon"}).get("sets")
    if not isinstance(sets, list) or not sets:
        raise WhatTrackError("unavailable")
    with _lock:
        _sets = (time.monotonic() + SETS_TTL_SECONDS, sets)
    return sets


def _look_up(card, card_set, api_key: str) -> dict:
    result = {"currency": "GBP", "as_of": None, "prices": []}
    if card.is_custom or normalize_tcgdex_language(card.lang) not in LANGUAGES:
        return result
    known_set = find_set(card, card_set, _known_sets(api_key))
    if known_set is None:
        return result
    for number in _search_numbers(card.number):
        cards, as_of = _search(api_key, known_set, number, LANGUAGES[normalize_tcgdex_language(card.lang)])
        match = find_card(card, cards)
        if match is not None:
            result.update(as_of=as_of, prices=ungraded_prices(match))
            break
    return result


def _search(api_key: str, known_set: dict, number: str, language: str) -> tuple[list[dict], str | None]:
    """Return every card of the set that WhatTrack's search finds for this number."""
    cards: list[dict] = []
    as_of = None
    for offset in range(0, MAX_CARDS_PER_LOOKUP, PAGE_SIZE):
        payload = _get(api_key, "/cards", {
            "q": number,
            "set": known_set["code"],
            "lang": language,
            "game": "pokemon",
            "limit": PAGE_SIZE,
            "offset": offset,
        })
        as_of = payload.get("as_of")
        page = payload.get("cards") or []
        cards += [
            item for item in page
            if known_set["name"] is None or (item.get("set") or {}).get("name") == known_set["name"]
        ]
        # More than one page is rare: the search also reads set names, such as "151".
        if len(page) < PAGE_SIZE:
            break
    return cards, as_of


def prices_for_card(card, card_set, user_id: int, api_key: str) -> dict:
    """Return this user's cached or freshly fetched UK prices for one card."""
    cache_key = (user_id, card.id)
    now = time.monotonic()
    with _lock:
        cached = _prices.get(cache_key)
        if cached and cached[0] > now:
            _prices.move_to_end(cache_key)
            return cached[1]
        paused = _paused_until.get(user_id, 0) - now
    if paused > 0:
        raise WhatTrackError("limit_reached", int(paused) + 1)
    try:
        result = _look_up(card, card_set, api_key)
    except WhatTrackError as error:
        if error.reason == "limit_reached":
            with _lock:
                _paused_until[user_id] = time.monotonic() + (error.retry_after or 60)
        raise
    with _lock:
        _prices[cache_key] = (time.monotonic() + PRICE_TTL_SECONDS, result)
        _prices.move_to_end(cache_key)
        while len(_prices) > MAX_CACHED_PRICES:
            _prices.popitem(last=False)
    return result


def forget_user(user_id: int) -> None:
    """Drop everything held for a user whose key changed or was removed."""
    with _lock:
        _paused_until.pop(user_id, None)
        for cache_key in [key for key in _prices if key[0] == user_id]:
            del _prices[cache_key]
