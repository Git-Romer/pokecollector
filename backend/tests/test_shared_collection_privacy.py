"""A shared read-only collection shows cards, not the owner's purchase data."""

import os
import unittest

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
        from api.auth import get_current_user
        from api.collection import router as collection_router
        from database import get_db
        from models import Card, CollectionItem, Set, User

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

        self.app = FastAPI()
        self.app.include_router(collection_router, prefix="/api/collection")
        self.app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(self.app)
        self.get_current_user = get_current_user

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def _as(self, user):
        self.app.dependency_overrides[self.get_current_user] = lambda: user

    def test_another_trainer_does_not_receive_the_owners_purchase_data(self):
        self._as(self.other)
        response = self.client.get(f"/api/collection/user/{self.owner.id}")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(len(payload), 1)
        self.assertIsNone(payload[0]["purchase_price"])
        self.assertEqual(payload[0]["product_sources"], [])
        # The card contents the shared view exists for are still present.
        self.assertEqual(payload[0]["card"]["name"], "Pikachu")
        self.assertEqual(payload[0]["quantity"], 2)

    def test_the_owner_still_receives_their_own_purchase_data(self):
        self._as(self.owner)
        response = self.client.get(f"/api/collection/user/{self.owner.id}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(float(response.json()[0]["purchase_price"]), 123.45)

    def test_redaction_is_not_written_back_to_the_owners_row(self):
        self._as(self.other)
        self.client.get(f"/api/collection/user/{self.owner.id}")
        # A later flush in this session must not persist a redacted value.
        self.db.commit()
        fresh = sessionmaker(bind=self.engine)()
        try:
            stored = fresh.query(type(self.item)).filter_by(id=self.item.id).one()
            self.assertEqual(float(stored.purchase_price), 123.45)
        finally:
            fresh.close()
