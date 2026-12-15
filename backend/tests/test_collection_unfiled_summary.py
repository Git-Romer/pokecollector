import unittest
import os
from datetime import timedelta
from unittest.mock import patch

try:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.collection import get_collection_unfiled_summary, router
    from database import Base, get_db
    from models import Binder, BinderCard, Card, CollectionItem, Set, Setting, User
    from services.auth import create_access_token

    API_TEST_DEPS_AVAILABLE = True
except ModuleNotFoundError:
    API_TEST_DEPS_AVAILABLE = False


@unittest.skipUnless(API_TEST_DEPS_AVAILABLE, "FastAPI/SQLAlchemy are not installed")
class CollectionUnfiledSummaryTests(unittest.TestCase):
    def setUp(self):
        engine = self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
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
        self.engine.dispose()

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

    def allocate(self, binder=None, item=None, quantity=1):
        item = item or self.filed_item
        row = BinderCard(binder_id=(binder or self.binder).id, card_id=item.card_id,
                         collection_item_id=item.id, required_quantity=quantity)
        self.db.add(row)
        self.db.commit()
        return row

    def test_empty_collection_returns_integer_zeroes(self):
        self.db.query(CollectionItem).delete()
        self.db.commit()
        self.assertEqual(self.summary(), {"items": 0, "copies": 0})

    def test_multiple_allocations_do_not_duplicate_or_subtract_unfiled_rows(self):
        self.allocate()
        second = Binder(name="Second binder", user_id=self.user.id, binder_type="collection")
        self.db.add(second)
        self.db.commit()
        self.allocate(binder=second, quantity=2)
        self.assertEqual(self.summary(), {"items": 1, "copies": 2})

    def test_planned_deck_reserves_nothing(self):
        planned = Binder(name="Plan", user_id=self.user.id, binder_type="deck")
        self.db.add(planned)
        self.db.commit()
        self.allocate(binder=planned)
        self.assertEqual(self.summary(), {"items": 2, "copies": 5})

    def test_legacy_null_binder_type_is_physical(self):
        self.binder.binder_type = None
        self.db.commit()
        self.allocate()
        self.assertEqual(self.summary(), {"items": 1, "copies": 2})

    def test_other_condition_or_finish_of_same_card_remains_unfiled(self):
        self.allocate()
        self.db.add(CollectionItem(user_id=self.user.id, card_id=self.card.id,
                                   quantity=4, condition="LP", variant="Holo", lang="en"))
        self.db.commit()
        self.assertEqual(self.summary(), {"items": 2, "copies": 6})

    def test_other_users_inventory_and_binders_do_not_change_owner_summary(self):
        other = User(username="misty", hashed_password="x", is_active=True)
        self.db.add(other)
        self.db.flush()
        other_binder = Binder(name="Other", user_id=other.id, binder_type="collection")
        self.db.add_all([other_binder, CollectionItem(user_id=other.id, card_id=self.card.id, quantity=99)])
        self.db.commit()
        # Defensive scope check, including an inconsistent foreign-user reference.
        self.allocate(binder=other_binder)
        self.assertEqual(self.summary(), {"items": 2, "copies": 5})
        self.assertEqual(get_collection_unfiled_summary(current_user=other, db=self.db), {"items": 1, "copies": 99})

    def test_private_custom_and_disabled_digital_visibility_match_collection(self):
        own = Card(id="custom-own", name="Own private", is_custom=True, custom_owner_id=self.user.id)
        hidden = Card(id="custom-hidden", name="Other private", is_custom=True, custom_owner_id=999)
        digital = Card(id="digital_en", name="Digital", is_digital=True, lang="en", set_id="sv1")
        self.db.add_all([own, hidden, digital])
        self.db.flush()
        for card in (own, hidden, digital):
            self.db.add(CollectionItem(user_id=self.user.id, card_id=card.id, quantity=7))
        self.db.add(Setting(key="tcgdex_digital_sets_enabled", value="false"))
        self.db.commit()
        self.assertEqual(self.summary(), {"items": 3, "copies": 12})

    def client(self):
        app = FastAPI()
        app.include_router(router, prefix="/api/collection")
        app.dependency_overrides[get_db] = lambda: self.db
        client = TestClient(app)
        self.addCleanup(client.close)
        return client

    def token_headers(self, user=None, expires_delta=None):
        claims = {"sub": str((user or self.user).id)}
        token = (create_access_token(claims) if expires_delta is None
                 else create_access_token(claims, expires_delta=expires_delta))
        return {"Authorization": "Bearer " + token}

    def test_http_summary_matches_real_collection_allocations_and_changes_no_data(self):
        self.allocate()
        before = self.db.query(CollectionItem.id, CollectionItem.user_id, CollectionItem.card_id,
                               CollectionItem.quantity, CollectionItem.condition, CollectionItem.variant).order_by(CollectionItem.id).all()
        allocations = self.db.query(BinderCard.id, BinderCard.collection_item_id, BinderCard.required_quantity).all()
        client = self.client()
        headers = self.token_headers()
        with patch.dict(os.environ, {"USER_MODE": "multi", "AUTH_MODE": "local"}):
            response = client.get("/api/collection/", headers=headers)
            self.assertEqual(response.status_code, 200, response.text)
            items = response.json()
            unfiled = [item for item in items if item["allocated_quantity"] == 0]
            self.assertEqual([item["available_quantity"] for item in items if item["id"] == self.filed_item.id], [2])
            summary = client.get("/api/collection/unfiled-summary", headers=headers)
        self.assertEqual(summary.status_code, 200, summary.text)
        self.assertEqual(summary.json(), {"items": len(unfiled), "copies": sum(item["quantity"] for item in unfiled)})
        self.assertEqual(summary.json(), {"items": 1, "copies": 2})
        self.assertEqual(self.db.query(CollectionItem.id, CollectionItem.user_id, CollectionItem.card_id,
                                      CollectionItem.quantity, CollectionItem.condition, CollectionItem.variant).order_by(CollectionItem.id).all(), before)
        self.assertEqual(self.db.query(BinderCard.id, BinderCard.collection_item_id, BinderCard.required_quantity).all(), allocations)

    def test_http_requires_valid_active_authentication_in_multi_user_mode(self):
        client = self.client()
        with patch.dict(os.environ, {"USER_MODE": "multi", "AUTH_MODE": "local"}):
            self.assertEqual(client.get("/api/collection/unfiled-summary").status_code, 401)
            self.assertEqual(client.get("/api/collection/unfiled-summary", headers=self.token_headers(expires_delta=timedelta(seconds=-30))).status_code, 401)
            self.user.is_active = False
            self.db.commit()
            self.assertEqual(client.get("/api/collection/unfiled-summary", headers=self.token_headers()).status_code, 401)

    def test_http_single_user_mode_retains_implicit_admin_access(self):
        self.user.role = "admin"
        self.db.commit()
        with patch.dict(os.environ, {"USER_MODE": "single", "AUTH_MODE": "local"}):
            response = self.client().get("/api/collection/unfiled-summary")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"items": 2, "copies": 5})


if __name__ == "__main__":
    unittest.main()
