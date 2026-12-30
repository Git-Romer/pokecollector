import unittest
from collections import OrderedDict
from types import SimpleNamespace
from unittest.mock import patch

try:
    import httpx
    from fastapi import HTTPException
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from api.cards import get_uk_prices
    from api.settings import (
        WhatTrackKeyUpdate,
        _get_user_settings,
        delete_whattrack_key,
        get_setting,
        get_whattrack_configuration,
        set_setting,
        update_settings,
        update_whattrack_key,
    )
    from database import Base
    from models import Card, Set, User, UserSetting
    from services import whattrack
    DEPS = True
except ModuleNotFoundError:
    DEPS = False

KEY = "example-key-123"
CARD_ID = "swsh12-138_en"
SETS = [
    {"code": "SIT", "name": "Silver Tempest", "lang": "en"},
    {"code": "UD", "name": "HS—Undaunted", "lang": "en"},
    {"code": "ONE", "name": "Twin", "lang": "en"},
    {"code": "TWO", "name": "Twin", "lang": "en"},
    {"code": "SV1a", "name": "Triplet Beat", "lang": "ja"},
    {"code": "SV1a", "name": "Triplet Beat Extras", "lang": "ja"},
]


def _item(**changes):
    return {
        "number": "138", "name": "Lugia V", "name_local": None, "variant": None,
        "set": {"code": "SIT", "name": "Silver Tempest"},
        "prices": [{"finish": "holo", "grader": None, "grade": None, "price": 1250, "basis": "uk_sales"}],
        **changes,
    }


def _card(**changes):
    return SimpleNamespace(**{
        "id": CARD_ID, "set_id": "swsh12", "number": "138", "name": "Lugia V",
        "lang": "en", "is_custom": False, **changes,
    })


@unittest.skipUnless(DEPS, "FastAPI/SQLAlchemy are not installed in this environment")
class WhatTrackMatchingTests(unittest.TestCase):
    def _find_set(self, name=None, abbreviation=None, **card):
        return whattrack.find_set(_card(**card), SimpleNamespace(name=name, abbreviation=abbreviation), SETS)

    def test_english_set_by_name_or_printed_code(self):
        expected = {"code": "SIT", "name": "Silver Tempest"}
        self.assertEqual(self._find_set(name="Silver Tempest"), expected)
        self.assertEqual(self._find_set(name="Other", abbreviation="sit"), expected)
        self.assertEqual(self._find_set(name="Undaunted")["code"], "UD")

    def test_unknown_or_ambiguous_set_is_not_guessed(self):
        self.assertIsNone(self._find_set())
        self.assertIsNone(self._find_set(name="Twin", abbreviation="ONE"))

    def test_other_languages_use_the_printed_code(self):
        self.assertEqual(self._find_set(lang="ja", set_id="SV1a"), {"code": "SV1a", "name": None})
        self.assertIsNone(self._find_set(lang="de", set_id="SV1a"))

    def test_number_and_name_must_both_fit(self):
        find = whattrack.find_card
        self.assertIsNotNone(find(_card(number="0138"), [_item(number="138/195")]))
        self.assertIsNotNone(find(_card(name="Flabébé"), [_item(name="Flabebe")]))
        self.assertIsNotNone(find(_card(name="ルギアV"), [_item(name_local="ルギアV")]))
        self.assertIsNone(find(_card(number="138a"), [_item()]))
        self.assertIsNone(find(_card(name="Lugia"), [_item()]))

    def test_special_prints_and_two_hits_give_no_card(self):
        self.assertIsNone(whattrack.find_card(_card(), [_item(variant="Stamped")]))
        self.assertIsNone(whattrack.find_card(_card(), [_item(), _item()]))

    def test_only_ungraded_known_finishes_with_a_price(self):
        base = {"finish": "holo", "grader": None, "price": 1250, "basis": "uk_sales"}
        prices = whattrack.ungraded_prices({"prices": [
            {**base, "grader": "PSA", "price": 9900},
            base,
            {**base, "finish": "reverse_holo", "price": 200, "basis": "estimate"},
            {**base, "finish": "normal", "price": 0},
            {**base, "finish": "cosmos"},
            {**base, "finish": "first_edition"},
            {**base, "finish": "first_edition_holo"},
        ]})
        self.assertEqual(prices, [
            {"variant": "Holo", "amount": 12.5, "basis": "uk_sales"},
            {"variant": "Reverse Holo", "amount": 2.0, "basis": "estimate"},
        ])


@unittest.skipUnless(DEPS, "FastAPI/SQLAlchemy are not installed in this environment")
class WhatTrackApiTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.addCleanup(self.db.close)
        user = User(username="ash", hashed_password="x", role="trainer", is_active=True)
        other = User(username="misty", hashed_password="x", role="admin", is_active=True)
        self.db.add_all([
            user, other,
            Set(id="swsh12_en", tcg_set_id="swsh12", name="Silver Tempest", lang="en"),
            Card(id=CARD_ID, tcg_card_id="swsh12-138", set_id="swsh12", number="138", name="Lugia V", lang="en"),
        ])
        self.db.commit()
        self.user_id, self.other_id = user.id, other.id
        self.requests = []
        self.others = []
        self.limited = False
        real_client = httpx.Client
        for target, value in (
            ("_sets", None),
            ("_prices", OrderedDict()),
            ("_paused_until", {}),
        ):
            self._patch(whattrack, target, value)
        self._patch(
            whattrack.httpx, "Client",
            lambda **options: real_client(transport=httpx.MockTransport(self._answer), **options),
        )

    def _patch(self, *args):
        patcher = patch.object(*args)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _answer(self, request):
        self.requests.append(request)
        if request.headers["authorization"] != f"Bearer {KEY}":
            return httpx.Response(401, json={"error": "invalid key"})
        if self.limited:
            return httpx.Response(429, headers={"Retry-After": "120"}, json={"error": "limit"})
        # Further words narrow the real search as well.
        name = request.url.params.get("q", "").partition(" ")[2]
        cards = [item for item in [*self.others, _item()] if not name or item["name"] == name]
        return httpx.Response(200, json={
            "/v2/usage": {},
            "/v2/sets": {"sets": SETS},
            "/v2/cards": {"as_of": "2026-01-02T00:00:00Z", "cards": cards[:50]},
        }[request.url.path])

    def _user(self, user_id=None):
        return self.db.get(User, user_id or self.user_id)

    def _save(self, key=KEY):
        return update_whattrack_key(WhatTrackKeyUpdate(api_key=key), self.db, self._user())

    def _prices(self, user_id=None):
        return get_uk_prices(CARD_ID, self.db, self._user(user_id))

    def test_off_without_a_key(self):
        self.assertFalse(get_whattrack_configuration(self.db, self._user())["configured"])
        self.assertEqual(self._prices()["status"], "not_configured")
        self.assertEqual(self.requests, [])

    def test_key_is_checked_before_saving_and_never_returned(self):
        with self.assertRaises(HTTPException) as refused:
            self._save("wrong-key-456")
        self.assertEqual((refused.exception.status_code, refused.exception.detail), (422, "invalid_key"))
        self.assertEqual(self.db.query(UserSetting).count(), 0)

        self.assertNotIn(KEY, str(self._save()))
        self.assertTrue(get_whattrack_configuration(self.db, self._user())["configured"])
        self.assertNotIn(KEY, str(_get_user_settings(self.db, self.user_id)))
        with self.assertRaises(HTTPException) as missing:
            get_setting(whattrack.WHATTRACK_KEY_SETTING, self.db, self._user())
        self.assertEqual(missing.exception.status_code, 404)

    def test_generic_settings_endpoints_refuse_the_key(self):
        with self.assertRaises(HTTPException):
            set_setting(whattrack.WHATTRACK_KEY_SETTING, {"value": KEY}, self.db, self._user())
        with self.assertRaises(HTTPException):
            update_settings({whattrack.WHATTRACK_KEY_SETTING: KEY}, self.db, self._user())
        self.assertEqual(self.db.query(UserSetting).count(), 0)

    def test_prices_are_cached_and_change_nothing_for_others(self):
        self._save()
        first = self._prices()
        self.assertEqual(first["status"], "ok")
        self.assertEqual(first["prices"], [{"variant": "Holo", "amount": 12.5, "basis": "uk_sales"}])
        asked = len(self.requests)
        self.assertEqual(self._prices(), first)
        self.assertEqual(self._prices(self.other_id)["status"], "not_configured")
        self.assertEqual(len(self.requests), asked)
        card = self.db.get(Card, CARD_ID)
        self.assertIsNone(card.price_market)
        self.assertIsNone(card.price_trend)

    def test_large_search_is_narrowed_by_name_and_drops_leading_zeros(self):
        self._save()
        self.db.get(Card, CARD_ID).number = "0138"
        self.db.commit()
        self.others = [_item(number=str(number), name=f"Card {number}") for number in range(1, 60)]
        self.assertEqual(len(self._prices()["prices"]), 1)
        searches = [request.url.params for request in self.requests if request.url.path == "/v2/cards"]
        self.assertEqual([query["q"] for query in searches], ["138", "138 Lugia V"])

    def test_lettered_numbers_are_searched_in_both_spellings(self):
        self.assertEqual(whattrack._search_numbers("BW04"), ["BW04", "bw4"])
        self.assertEqual(whattrack._search_numbers("004/165"), ["4"])

    def test_limit_pauses_further_requests(self):
        self._save()
        self.limited = True
        self.assertEqual(self._prices()["status"], "limit_reached")
        asked = len(self.requests)
        self.assertEqual(self._prices()["status"], "limit_reached")
        self.assertEqual(len(self.requests), asked)

    def test_removing_the_key_turns_it_off(self):
        self._save()
        self._prices()
        self.assertFalse(delete_whattrack_key(self.db, self._user())["configured"])
        self.assertEqual(self._prices()["status"], "not_configured")


if __name__ == "__main__":
    unittest.main()
