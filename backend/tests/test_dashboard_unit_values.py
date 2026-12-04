"""Most valuable cards rank individual copies, not the size of a holding (#479)."""
import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.dashboard import get_dashboard
from database import Base
from models import Card, CollectionItem, User


class DashboardUnitValueTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.addCleanup(self.db.close)
        self.user = User(username="unit-price-review", hashed_password="unused")
        self.cheap = Card(id="cheap_en", name="Many inexpensive copies", lang="en",
                          price_trend=1, price_market=3)
        self.expensive = Card(id="expensive_en", name="One valuable copy", lang="en",
                              price_trend=10, price_market=2)
        self.db.add_all([self.user, self.cheap, self.expensive])
        self.db.flush()
        self.db.add_all([
            CollectionItem(user_id=self.user.id, card_id=self.cheap.id, quantity=22, variant="Normal"),
            CollectionItem(user_id=self.user.id, card_id=self.expensive.id, quantity=1, variant="Normal"),
        ])
        self.db.commit()

    def test_ranking_uses_single_card_price_and_preserves_holding_and_portfolio_totals(self):
        result = get_dashboard(db=self.db, current_user=self.user, price_field="price_trend")
        self.assertEqual([row["id"] for row in result["top_cards"]], ["expensive_en", "cheap_en"])
        cheap = next(row for row in result["top_cards"] if row["id"] == "cheap_en")
        self.assertEqual(cheap["display_price"], 1)
        self.assertEqual(cheap["quantity"], 22)
        self.assertEqual(cheap["total_value"], 22)
        self.assertEqual(result["total_value"], 32)

    def test_ranking_respects_selected_price_field(self):
        result = get_dashboard(db=self.db, current_user=self.user, price_field="price_market")
        self.assertEqual([row["id"] for row in result["top_cards"]], ["cheap_en", "expensive_en"])
        self.assertEqual(result["top_cards"][0]["display_price"], 3)
        self.assertEqual(result["total_value"], 68)
