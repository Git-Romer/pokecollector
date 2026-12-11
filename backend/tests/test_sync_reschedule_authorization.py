"""Authorization-only slice of lamiskin's PR #497; cadence policy stays unchanged."""

import os
import unittest
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET_KEY", "isolated-sync-authorization-test")

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from api.auth import get_current_user
from api.sync import router
from database import Base, get_db
from models import Setting, User


class SyncRescheduleAuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.admin = User(username="admin", hashed_password="x", role="admin")
        self.trainer = User(username="trainer", hashed_password="x", role="trainer")
        self.db.add_all([self.admin, self.trainer])
        self.db.commit()
        self.app = FastAPI()
        self.app.include_router(router, prefix="/api/sync")
        self.app.dependency_overrides[get_db] = lambda: self.db
        self.app.dependency_overrides[get_current_user] = lambda: self.trainer
        self.client = TestClient(self.app)
        self.price_schedule = self.enterContext(
            patch("services.scheduler.reschedule_price_sync")
        )
        self.full_schedule = self.enterContext(
            patch("services.scheduler.reschedule_full_sync")
        )
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self.db.close)
        self.addCleanup(self.client.close)

    def test_trainer_cannot_reschedule_prices_or_write_settings(self):
        response = self.client.post(
            "/api/sync/reschedule-prices", json={"interval_minutes": 60}
        )
        self.assertEqual(response.status_code, 403)
        self.assertIsNone(self.db.query(Setting).first())
        self.price_schedule.assert_not_called()

    def test_trainer_cannot_reschedule_full_or_write_settings(self):
        response = self.client.post(
            "/api/sync/reschedule-full", json={"interval_days": 7}
        )
        self.assertEqual(response.status_code, 403)
        self.assertIsNone(self.db.query(Setting).first())
        self.full_schedule.assert_not_called()

    def test_admin_can_keep_the_existing_thirty_minute_price_interval(self):
        self.app.dependency_overrides[get_current_user] = lambda: self.admin
        response = self.client.post(
            "/api/sync/reschedule-prices", json={"interval_minutes": 30}
        )
        self.assertEqual(response.status_code, 200)
        setting = self.db.query(Setting).filter_by(
            key="price_sync_interval_minutes"
        ).one()
        self.assertEqual(setting.value, "30")
        self.price_schedule.assert_called_once_with(30)

    def test_admin_keeps_the_existing_full_sync_default(self):
        self.app.dependency_overrides[get_current_user] = lambda: self.admin
        response = self.client.post("/api/sync/reschedule-full", json={})
        self.assertEqual(response.status_code, 200)
        setting = self.db.query(Setting).filter_by(key="full_sync_interval_days").one()
        self.assertEqual(setting.value, "5")
        self.full_schedule.assert_called_once_with(5)
