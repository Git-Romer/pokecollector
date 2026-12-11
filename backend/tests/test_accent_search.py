import unittest

try:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from api.cards import search_cards
    from database import Base
    from models import Card, Setting, User
    from services.text_search import strip_diacritics
    API_TEST_DEPS_AVAILABLE = True
except ModuleNotFoundError:
    API_TEST_DEPS_AVAILABLE = False


@unittest.skipUnless(API_TEST_DEPS_AVAILABLE, "FastAPI/SQLAlchemy are not installed in this lightweight test environment")
class AccentInsensitiveSearchTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        Session = sessionmaker(bind=engine)
        self.db = Session()
        self.user = User(username="ash", hashed_password="x", role="trainer", is_active=True)
        self.db.add_all([
            self.user,
            Setting(key="tcgdex_sync_languages", value="en,de,ja"),
            Card(
                id="sv1-1_en",
                tcg_card_id="sv1-1",
                name="Pokégear 3.0",
                set_id="sv1",
                number="1",
                rarity="Spécial",
                types=["Item"],
                supertype="Trainer",
                subtypes=["Item"],
                trainer_type="Item",
                artist="José García",
                lang="en",
                is_custom=False,
            ),
            Card(
                id="sv1-2_en",
                tcg_card_id="sv1-2",
                name="Éclair Energy",
                set_id="sv1",
                number="2",
                types=["Lightning"],
                supertype="Energy",
                subtypes=["Basic"],
                energy_type="Basic",
                lang="en",
                is_custom=False,
            ),
            Card(
                id="sv1-3_en",
                tcg_card_id="sv1-3",
                name="Professor's Research",
                set_id="sv1",
                number="3",
                supertype="Trainer",
                subtypes=["Supporter"],
                trainer_type="Supporter",
                lang="en",
                is_custom=False,
            ),
            Card(
                id="sv2-1_fr",
                tcg_card_id="sv2-1",
                name="Flabébé",
                set_id="sv2",
                number="1",
                lang="fr",
                is_custom=False,
            ),
            Card(
                id="jp-1_ja",
                tcg_card_id="jp-1",
                name="フシギダネ",
                set_id="jp",
                number="1",
                lang="ja",
                is_custom=False,
            ),
        ])
        self.db.commit()
        self.db.refresh(self.user)

    def tearDown(self):
        self.db.close()

    def _search_names(self, **kwargs):
        result = search_cards(type_filter=None, db=self.db, current_user=self.user, **kwargs)
        return [card["name"] for card in result["data"]]

    def test_strip_diacritics_normalizes_accents_and_case(self):
        self.assertEqual(strip_diacritics("Pokégear"), "pokegear")
        self.assertEqual(strip_diacritics("FLABÉBÉ"), "flabebe")

    def test_strip_diacritics_keeps_kana_voicing_marks(self):
        # Dakuten and handakuten belong to the syllable, so two names that
        # differ only by them must not normalise to the same key: カラカラ
        # (Cubone) and ガラガラ (Marowak) are different cards.
        self.assertEqual(strip_diacritics("ガラル"), "ガラル")
        self.assertEqual(strip_diacritics("フシギダネ"), "フシギダネ")
        self.assertEqual(strip_diacritics("パルキア"), "パルキア")
        self.assertNotEqual(strip_diacritics("カラカラ"), strip_diacritics("ガラガラ"))
        # Half-width input reaches the same key.
        self.assertEqual(strip_diacritics("ﾊﾟﾙｷｱ"), "パルキア")

    def test_strip_diacritics_returns_one_normal_form(self):
        # NFKD decomposes Hangul as well as kana; the key is NFC so a name is
        # one form here and in the catalogue.
        self.assertEqual(strip_diacritics("가라르"), "가라르")
        # A combining mark that is not a voicing mark is still dropped, and it
        # must not break the following character.
        self.assertEqual(strip_diacritics("カ\u0301"), "カ")
        self.assertEqual(strip_diacritics("カ\u0301\u0301"), "カ")

    def test_name_search_matches_without_diacritics(self):
        self.assertEqual(self._search_names(name="Pokegear 3.0"), ["Pokégear 3.0"])
        self.assertEqual(self._search_names(name="pokegear"), ["Pokégear 3.0"])
        self.assertEqual(self._search_names(name="Pokégear"), ["Pokégear 3.0"])
        self.assertEqual(self._search_names(name="eclair"), ["Éclair Energy"])

    def test_non_latin_search_preserves_script_specific_diacritics(self):
        self.assertEqual(self._search_names(name="フシギダネ"), ["フシギダネ"])

    def test_artist_and_rarity_filters_match_without_diacritics(self):
        self.assertEqual(self._search_names(artist="Jose Garcia"), ["Pokégear 3.0"])
        self.assertEqual(self._search_names(rarity="Special"), ["Pokégear 3.0"])

    def test_category_filter_matches_base_card_metadata(self):
        self.assertEqual(self._search_names(category="Energy"), ["Éclair Energy"])

    def test_subtype_filter_matches_base_card_metadata(self):
        self.assertEqual(self._search_names(subtype="Supporter"), ["Professor's Research"])

    def test_accent_search_still_respects_language_visibility(self):
        self.assertEqual(self._search_names(name="Flabebe"), [])


if __name__ == "__main__":
    unittest.main()
