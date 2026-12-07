import unittest

try:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from api.collection import get_collection_unfiled_summary
    from database import Base
    from models import Binder, BinderCard, Card, CollectionItem, Set, User

    API_TEST_DEPS_AVAILABLE = True
except ModuleNotFoundError:
    API_TEST_DEPS_AVAILABLE = False


@unittest.skipUnless(API_TEST_DEPS_AVAILABLE, "FastAPI/SQLAlchemy are not installed")
class CollectionUnfiledSummaryTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.user = User(username="ash", hashed_password="x", role="trainer", is_active=True)
        self.set = Set(id="sv1_en", tcg_set_id="sv1", name="Scarlet & Violet", abbreviation="SV1", lang="en")
        self.card = Card(id="sv1-25_en", tcg_card_id="sv1-25", name="Pikachu", set_id="sv1", number="25", lang="en")
        self.other_card = Card(id="sv1-26_en", tcg_card_id="sv1-26", name="Raichu", set_id="sv1", number="26", lang="en")
        self.db.add_all([self.user, self.set, self.card, self.other_card])
        self.db.commit()
        self.filed_item = CollectionItem(
            card_id=self.card.id, user_id=self.user.id, quantity=3,
            condition="NM", variant="Normal", lang="en",
        )
        self.unfiled_item = CollectionItem(
            card_id=self.other_card.id, user_id=self.user.id, quantity=2,
            condition="NM", variant="Normal", lang="en",
        )
        self.binder = Binder(name="Binder", user_id=self.user.id, binder_type="collection")
        self.db.add_all([self.filed_item, self.unfiled_item, self.binder])
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def summary(self):
        return get_collection_unfiled_summary(current_user=self.user, db=self.db)

    def test_untouched_collection_is_entirely_unfiled(self):
        self.assertEqual(self.summary(), {"items": 2, "copies": 5})

    def test_allocating_any_copy_files_the_whole_row(self):
        self.db.add(BinderCard(
            binder_id=self.binder.id,
            card_id=self.card.id,
            collection_item_id=self.filed_item.id,
            required_quantity=1,
        ))
        self.db.commit()

        self.assertEqual(self.summary(), {"items": 1, "copies": 2})

    def test_planned_rows_do_not_count_as_filing(self):
        wishlist = Binder(name="Planned", user_id=self.user.id, binder_type="wishlist")
        self.db.add(wishlist)
        self.db.flush()
        self.db.add(BinderCard(
            binder_id=wishlist.id,
            card_id=self.card.id,
            collection_item_id=self.filed_item.id,
            required_quantity=3,
        ))
        self.db.commit()

        self.assertEqual(self.summary(), {"items": 2, "copies": 5})

    def test_real_deck_allocation_files_the_row(self):
        deck = Binder(name="Deck", user_id=self.user.id, binder_type="physical_deck", target_size=60)
        self.db.add(deck)
        self.db.flush()
        self.db.add(BinderCard(
            binder_id=deck.id,
            card_id=self.card.id,
            collection_item_id=self.filed_item.id,
            required_quantity=2,
        ))
        self.db.commit()

        self.assertEqual(self.summary(), {"items": 1, "copies": 2})


if __name__ == "__main__":
    unittest.main()
