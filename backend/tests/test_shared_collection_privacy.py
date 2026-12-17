"""A shared read-only collection shows cards, not the owner's purchase data.

The shared endpoint has never attached product links: its rows reach the
response with an empty ``product_sources`` list for every caller. The redaction
of that field is therefore defensive, and the enriched-row tests below mock the
existing annotation boundary so the redaction is exercised against a row that
really carries a link.
"""

import datetime
import os
import unittest
from unittest.mock import patch

# Resolve the signing key before services.auth is imported, so importing the
# application graph does not try to write /app/auth.
os.environ.setdefault("JWT_SECRET_KEY", "unit-test-shared-collection-key")

try:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    API_TEST_DEPS_AVAILABLE = True
except ModuleNotFoundError:  # pragma: no cover - lightweight environments
    API_TEST_DEPS_AVAILABLE = False


def _sqlite_session():
    from database import Base

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    return engine, Session


@unittest.skipUnless(API_TEST_DEPS_AVAILABLE, "FastAPI/httpx are not installed")
class SharedCollectionPrivacyTests(unittest.TestCase):
    def setUp(self):
        from api import collection as collection_api
        from api.auth import get_current_user
        from api.collection import router as collection_router
        from database import get_db
        from models import Card, CollectionItem, ProductCard, ProductPurchase, Set, User

        self.engine, Session = _sqlite_session()
        self.db = Session()
        self.owner = User(username="owner", hashed_password="x", is_active=True)
        self.other = User(username="other", hashed_password="x", is_active=True)
        self.db.add_all([self.owner, self.other])
        self.db.commit()
        self.db.add(Set(id="share1", name="Shared Set", lang="en"))
        self.db.add(
            Card(id="share1-1", name="Pikachu", set_id="share1", number="1", lang="en")
        )
        self.db.commit()
        self.item = CollectionItem(
            card_id="share1-1",
            user_id=self.owner.id,
            quantity=2,
            condition="NM",
            variant="Normal",
            lang="en",
            purchase_price=123.45,
        )
        self.db.add(self.item)
        self.db.commit()
        product = ProductPurchase(
            product_name="Pikachu Collection Box",
            product_type="Collection Box",
            purchase_price=49.99,
            purchase_date=datetime.date(2026, 5, 30),
            user_id=self.owner.id,
        )
        self.db.add(product)
        self.db.commit()
        self.product_card = ProductCard(
            product_id=product.id,
            user_id=self.owner.id,
            card_id="share1-1",
            collection_item_id=self.item.id,
            initial_quantity=2,
            active_quantity=1,
            sold_quantity=0,
            condition="NM",
            variant="Normal",
            lang="en",
            purchase_price=123.45,
        )
        self.db.add(self.product_card)
        self.db.commit()

        self.app = FastAPI()
        self.app.include_router(collection_router, prefix="/api/collection")
        self.app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(self.app)
        self.get_current_user = get_current_user
        self.real_annotate_standard_legality = collection_api._annotate_standard_legality

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def _as(self, user):
        self.app.dependency_overrides[self.get_current_user] = lambda: user

    def _enriched_annotation(self, items, legal_fingerprints):
        """Reach the route with rows carrying the owner's real product links."""
        from services.product_sources import annotate_product_sources

        items = self.real_annotate_standard_legality(items, legal_fingerprints)
        return annotate_product_sources(self.db, self.owner, items)

    def _request_with_enriched_rows(self, user):
        with patch(
            "api.collection._annotate_standard_legality",
            side_effect=self._enriched_annotation,
        ):
            return self.client.get(f"/api/collection/user/{self.owner.id}")

    def test_another_trainer_does_not_receive_the_owners_purchase_data(self):
        self._as(self.other)
        response = self.client.get(f"/api/collection/user/{self.owner.id}")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(len(payload), 1)
        self.assertIsNone(payload[0]["purchase_price"])
        # The endpoint does not attach product links; the enriched-row test
        # below covers the defensive redaction of a populated list.
        self.assertEqual(payload[0]["product_sources"], [])
        # The card contents the shared view exists for are still present.
        self.assertEqual(payload[0]["card"]["name"], "Pikachu")
        self.assertEqual(payload[0]["quantity"], 2)

    def test_the_owner_still_receives_their_own_purchase_price(self):
        self._as(self.owner)
        response = self.client.get(f"/api/collection/user/{self.owner.id}")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(float(payload[0]["purchase_price"]), 123.45)
        # Baseline owner view: this route has never attached product links.
        self.assertEqual(payload[0]["product_sources"], [])

    def test_enriched_owner_row_carries_its_product_links(self):
        self._as(self.owner)
        response = self._request_with_enriched_rows(self.owner)
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(len(payload[0]["product_sources"]), 1)
        source = payload[0]["product_sources"][0]
        self.assertEqual(source["product_name"], "Pikachu Collection Box")
        self.assertEqual(source["active_quantity"], 1)

    def test_redaction_withholds_links_from_an_enriched_row(self):
        self._as(self.other)
        response = self._request_with_enriched_rows(self.other)
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertIsNone(payload[0]["purchase_price"])
        self.assertEqual(payload[0]["product_sources"], [])

    def test_redaction_is_not_written_back_to_the_owners_row(self):
        self._as(self.other)
        self._request_with_enriched_rows(self.other)
        self._as(self.owner)
        self._request_with_enriched_rows(self.owner)
        # A later flush in this session must not persist a redacted value.
        self.db.commit()
        fresh = sessionmaker(bind=self.engine)()
        try:
            stored = fresh.query(type(self.item)).filter_by(id=self.item.id).one()
            self.assertEqual(float(stored.purchase_price), 123.45)
            source = fresh.query(type(self.product_card)).filter_by(id=self.product_card.id).one()
            self.assertEqual(int(source.active_quantity), 1)
            self.assertEqual(source.collection_item_id, self.item.id)
        finally:
            fresh.close()
