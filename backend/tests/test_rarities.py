import unittest

try:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from api.analytics import get_rarity_stats
    from api.cards import list_card_rarities, router, search_cards
    from database import Base
    from models import Card, CollectionItem, Setting, User, WishlistItem
    from schemas import CardBase
    from services.public_profile import public_wishlist_facets, public_wishlist_items
    from services.rarities import RARITY_ORDER, _OTHER_NAMES, canonical_rarity, rarity_rank
    API_TEST_DEPS_AVAILABLE = True
except ModuleNotFoundError:
    API_TEST_DEPS_AVAILABLE = False

CARDS = [
    ("secret", "Secret Rare", "en"), ("common", "Common", "en"), ("blank", None, "en"),
    ("double", "Double rare", "en"), ("uncommon", "Uncommon", "en"), ("ultra", "Ultra Rare", "en"),
    ("rare", "Rare", "en"), ("holo", "Holo Rare", "en"), ("oldholo", "Rare Holo", "en"),
    ("illustration", "Illustration rare", "en"), ("special", "Special illustration rare", "en"),
    ("none", "None", "en"), ("empty", "", "en"), ("odd", "Made Up", "en"),
    ("dcommon", "Häufig", "de"), ("drare", "Selten", "de"), ("dultra", "Ultra Selten", "de"),
]


@unittest.skipUnless(API_TEST_DEPS_AVAILABLE, "FastAPI/SQLAlchemy are not installed in this lightweight test environment")
class RarityTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.user = User(username="ash", hashed_password="x", role="trainer", is_active=True)
        self.db.add_all([self.user, Setting(key="tcgdex_sync_languages", value="en,de")])
        self.db.add_all([
            Card(id=f"{key}_{lang}", tcg_card_id=key, name=key, set_id="test", number="1",
                 rarity=rarity, lang=lang, is_custom=False)
            for key, rarity, lang in CARDS
        ])
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def _names(self, **kwargs):
        kwargs.setdefault("lang", "en")
        result = search_cards(type_filter=None, page_size=50, db=self.db, current_user=self.user, **kwargs)
        return [card["name"] for card in result["data"]]

    def test_filter_matches_the_whole_rarity_only(self):
        self.assertEqual(self._names(rarity="Common"), ["common"])
        self.assertEqual(self._names(rarity="Rare"), ["rare"])
        self.assertEqual(self._names(rarity="Illustration Rare"), ["illustration"])

    def test_filter_finds_every_name_of_a_rarity(self):
        self.assertEqual(self._names(rarity="Holo Rare"), ["holo", "oldholo"])
        self.assertEqual(self._names(rarity="Common", lang="all"), ["common", "dcommon"])
        self.assertEqual(self._names(rarity="Rare", lang="de"), ["drare"])

    def test_filter_accepts_names_from_older_links(self):
        self.assertEqual(self._names(rarity="Rare Ultra"), ["ultra"])
        self.assertEqual(self._names(rarity="Rare Secret"), ["secret"])

    def test_search_sorts_common_to_rare_with_unranked_last(self):
        ranked = ["common", "uncommon", "rare", "holo", "oldholo", "double", "illustration", "ultra", "secret", "special"]
        unranked = ["blank", "empty", "none", "odd"]
        self.assertEqual(self._names(sort_by="rarity"), ranked + unranked)
        descending = self._names(sort_by="rarity", sort_order="desc")
        self.assertEqual(descending[:3], ["special", "secret", "ultra"])
        self.assertEqual(descending[-5:], ["common", *unranked])

    def test_available_rarities_follow_the_language(self):
        english = list_card_rarities(lang="en", db=self.db, current_user=self.user)
        self.assertEqual(english, [
            "Common", "Uncommon", "Rare", "Holo Rare", "Double rare", "Illustration rare",
            "Ultra Rare", "Secret Rare", "Special illustration rare", "Made Up",
        ])
        german = list_card_rarities(lang="de", db=self.db, current_user=self.user)
        self.assertEqual(german, ["Common", "Rare", "Ultra Rare"])

    def test_rarities_route_is_not_taken_for_a_card_id(self):
        paths = [route.path for route in router.routes]
        self.assertLess(paths.index("/rarities"), paths.index("/{card_id}"))

    def test_public_wishlist_uses_the_same_order(self):
        for key in ("ultra", "common", "blank", "uncommon"):
            self.db.add(WishlistItem(user_id=self.user.id, card_id=f"{key}_en", quantity=1))
        self.db.commit()
        for order, expected in (
            ("asc", ["common", "uncommon", "ultra", "blank"]), ("desc", ["ultra", "uncommon", "common", "blank"]),
        ):
            items, _ = public_wishlist_items(self.db, self.user, sort="rarity", order=order)
            self.assertEqual([item.card.name for item in items], expected)
        self.assertEqual(public_wishlist_facets(self.db, self.user)["rarities"], ["Common", "Uncommon", "Ultra Rare"])

    def test_statistics_count_one_rarity_once(self):
        for key in ("common_en", "dcommon_de", "none_en", "blank_en"):
            self.db.add(CollectionItem(user_id=self.user.id, card_id=key, quantity=1))
        self.db.commit()
        stats = get_rarity_stats(price_field="price_trend", db=self.db, current_user=self.user)
        self.assertEqual({row["rarity"]: row["count"] for row in stats}, {"Common": 2, "Unknown": 2})

    def test_order_follows_published_pack_odds_and_pocket_symbols(self):
        for same_product in (
            ("Holo Rare", "Holo Rare V", "Shiny rare V", "Holo Rare VMAX", "Ultra Rare", "Secret Rare"),
            ("Rare", "Double rare", "Illustration rare", "Ultra Rare", "ACE SPEC Rare", "Special illustration rare", "Hyper rare"),
            ("Shiny rare", "Double rare", "Shiny Ultra Rare", "Ultra Rare", "Special illustration rare"),
            ("Ultra Rare", "Mega Attack Rare", "Special illustration rare", "Mega Hyper Rare"),
            ("Pikachu Rare", "Double rare", "Special illustration rare", "Futuristic Rare", "RGB Rare"),
            ("One Diamond", "Two Diamond", "Three Diamond", "Four Diamond", "One Star", "One Shiny",
             "Two Star", "Two Shiny", "Three Star", "Crown"),
        ):
            self.assertEqual(sorted(same_product, key=rarity_rank), list(same_product))

    def test_names_are_unambiguous_and_ranked(self):
        others = [name.lower() for names in _OTHER_NAMES.values() for name in names]
        self.assertEqual(len(others), len(set(others)))
        self.assertFalse(set(others) & {name.lower() for name in RARITY_ORDER})
        self.assertLessEqual(set(_OTHER_NAMES), set(RARITY_ORDER))
        self.assertEqual(canonical_rarity("Une Étoile"), "One Star")
        self.assertEqual(CardBase(id="x", name="x", rarity="Häufig").model_dump()["rarity_rank"], rarity_rank("Common"))
        self.assertIsNone(CardBase(id="x", name="x", rarity="None").model_dump()["rarity_rank"])


if __name__ == "__main__":
    unittest.main()
