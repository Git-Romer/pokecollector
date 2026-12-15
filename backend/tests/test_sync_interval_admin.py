"""Regression tests for admin-only sync rescheduling and bounded intervals.

Both HTTP writers share bounded selectable cadences. Stored schedules preserve
valid legacy custom values while rejecting unsafe intervals before APScheduler
can interpret zero as a one-second interval.
"""

import os
import unittest
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET_KEY", "unit-test-sync-interval-key")

try:
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from api.auth import get_current_user
    from api.settings import (
        _coerce_setting_value,
        router as settings_router,
    )
    from api.sync import router as sync_router
    from database import Base, get_db
    from models import Setting, User
    from services import scheduler as scheduler_module
    from services.sync_intervals import (
        DEFAULT_FULL_SYNC_INTERVAL_DAYS,
        DEFAULT_PRICE_SYNC_INTERVAL_MINUTES,
        FULL_SYNC_INTERVAL_DAYS,
        PRICE_SYNC_INTERVAL_MINUTES,
    )

    DEPS_AVAILABLE = True
except ModuleNotFoundError:  # pragma: no cover - lightweight environments
    DEPS_AVAILABLE = False


def _sqlite_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    return engine, Session()


class _ApiTestCase(unittest.TestCase):
    router = None
    prefix = ""

    def setUp(self):
        self.engine, self.db = _sqlite_db()
        self.admin = User(username="admin", hashed_password="x", role="admin")
        self.trainer = User(username="trainer", hashed_password="x", role="trainer")
        self.db.add_all([self.admin, self.trainer])
        self.db.commit()

        self.app = FastAPI()
        self.app.include_router(self.router, prefix=self.prefix)
        self.app.dependency_overrides[get_db] = lambda: self.db
        self._set_user(self.trainer)
        self.client = TestClient(self.app)

    def tearDown(self):
        self.client.close()
        self.db.close()
        self.engine.dispose()

    def _set_user(self, user):
        self.app.dependency_overrides[get_current_user] = lambda: user

    def _stored(self, key):
        return self.db.query(Setting).filter(Setting.key == key).first()


@unittest.skipUnless(DEPS_AVAILABLE, "FastAPI/httpx are not installed")
class SyncRescheduleAuthorizationTests(_ApiTestCase):
    router = sync_router
    prefix = "/api/sync"


    def test_admin_can_reschedule_prices_and_value_is_persisted(self):
        self._set_user(self.admin)
        response = self.client.post(
            "/api/sync/reschedule-prices", json={"interval_minutes": 120}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self._stored("price_sync_interval_minutes").value, "120"
        )

    def test_admin_can_reschedule_full_and_value_is_persisted(self):
        self._set_user(self.admin)
        response = self.client.post(
            "/api/sync/reschedule-full", json={"interval_days": 7}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self._stored("full_sync_interval_days").value, "7")

    def test_admin_reschedule_rejects_values_outside_the_allowlist(self):
        self._set_user(self.admin)
        for endpoint, field, key in (
            ("/api/sync/reschedule-prices", "interval_minutes", "price_sync_interval_minutes"),
            ("/api/sync/reschedule-full", "interval_days", "full_sync_interval_days"),
        ):
            for invalid in (0, -5, "abc", 61):
                with self.subTest(endpoint=endpoint, value=invalid):
                    response = self.client.post(endpoint, json={field: invalid})
                    self.assertEqual(response.status_code, 422)
                    self.assertIsNone(self._stored(key))

    def test_invalid_requests_preserve_existing_settings_and_jobs(self):
        self._set_user(self.admin)
        for endpoint, field, key, saved, reschedule in (
            ("reschedule-prices", "interval_minutes", "price_sync_interval_minutes",
             "90", "reschedule_price_sync"),
            ("reschedule-full", "interval_days", "full_sync_interval_days",
             "10", "reschedule_full_sync"),
        ):
            self.db.add(Setting(key=key, value=saved))
            self.db.commit()
            with patch.object(scheduler_module, reschedule) as change_job:
                for invalid in (None, True, False, 1.5, [], {}, "9" * 100):
                    with self.subTest(endpoint=endpoint, value=invalid):
                        response = self.client.post(
                            f"/api/sync/{endpoint}", json={field: invalid}
                        )
                        self.assertEqual(response.status_code, 422)
                        self.assertEqual(self._stored(key).value, saved)
                change_job.assert_not_called()

    def test_omitted_price_interval_is_rejected_explicitly(self):
        self._set_user(self.admin)
        response = self.client.post("/api/sync/reschedule-prices", json={})
        self.assertEqual(response.status_code, 422)
        detail = response.json()["detail"]
        self.assertIn("required", detail)
        self.assertIn("60", detail)
        self.assertIn("1440", detail)
        self.assertIsNone(self._stored("price_sync_interval_minutes"))



@unittest.skipUnless(DEPS_AVAILABLE, "FastAPI/httpx are not installed")
class SettingsIntervalWriterTests(_ApiTestCase):
    router = settings_router
    prefix = "/api/settings"

    def test_admin_can_save_allowlisted_intervals(self):
        self._set_user(self.admin)
        for key, value in (
            ("price_sync_interval_minutes", "60"),
            ("full_sync_interval_days", "30"),
        ):
            with self.subTest(key=key):
                response = self.client.post(
                    f"/api/settings/{key}", json={"value": value}
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(self._stored(key).value, value)

    def test_trainer_cannot_save_an_allowlisted_interval(self):
        response = self.client.post(
            "/api/settings/price_sync_interval_minutes", json={"value": "60"}
        )
        self.assertEqual(response.status_code, 403)
        self.assertIsNone(self._stored("price_sync_interval_minutes"))

    def test_invalid_intervals_are_rejected_before_any_write(self):
        self._set_user(self.admin)
        for key in ("price_sync_interval_minutes", "full_sync_interval_days"):
            for invalid in (0, -5, "abc", 61):
                with self.subTest(key=key, value=invalid):
                    response = self.client.post(
                        f"/api/settings/{key}", json={"value": invalid}
                    )
                    self.assertEqual(response.status_code, 422)
                    self.assertIsNone(self._stored(key))


@unittest.skipUnless(DEPS_AVAILABLE, "FastAPI/httpx are not installed")
class SettingCoercionTests(unittest.TestCase):
    def test_coercion_rejects_invalid_intervals(self):
        for key in ("price_sync_interval_minutes", "full_sync_interval_days"):
            for invalid in (0, -5, "abc", 61):
                with self.subTest(key=key, value=invalid):
                    with self.assertRaises(HTTPException) as ctx:
                        _coerce_setting_value(key, invalid)
                    self.assertEqual(ctx.exception.status_code, 422)

    def test_coercion_accepts_every_allowlisted_value(self):
        for minutes in PRICE_SYNC_INTERVAL_MINUTES:
            with self.subTest(key="price_sync_interval_minutes", value=minutes):
                self.assertEqual(
                    _coerce_setting_value("price_sync_interval_minutes", minutes),
                    str(minutes),
                )
                self.assertEqual(
                    _coerce_setting_value("price_sync_interval_minutes", str(minutes)),
                    str(minutes),
                )
        for days in FULL_SYNC_INTERVAL_DAYS:
            with self.subTest(key="full_sync_interval_days", value=days):
                self.assertEqual(
                    _coerce_setting_value("full_sync_interval_days", days),
                    str(days),
                )


class _FakeRow:
    def __init__(self, value):
        self.value = value


class _FakeQuery:
    def __init__(self, row):
        self._row = row

    def filter(self, *_args, **_kwargs):
        return self

    def first(self):
        return self._row


class _FakeSession:
    def __init__(self, row):
        self._row = row

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def query(self, *_args, **_kwargs):
        return _FakeQuery(self._row)


@unittest.skipUnless(DEPS_AVAILABLE, "backend scheduler dependencies are not installed")
class SchedulerIntervalFallbackTests(unittest.TestCase):
    def _read_full(self, row_value):
        row = None if row_value is None else _FakeRow(row_value)
        with patch("database.SessionLocal", return_value=_FakeSession(row)):
            return scheduler_module._get_full_sync_interval_days()

    def _read_price(self, row_value):
        row = None if row_value is None else _FakeRow(row_value)
        with patch("database.SessionLocal", return_value=_FakeSession(row)):
            return scheduler_module._get_price_sync_interval_minutes()

    def test_missing_row_uses_the_default(self):
        self.assertEqual(self._read_full(None), DEFAULT_FULL_SYNC_INTERVAL_DAYS)
        self.assertEqual(self._read_price(None), DEFAULT_PRICE_SYNC_INTERVAL_MINUTES)

    def test_allowlisted_stored_values_are_used(self):
        self.assertEqual(self._read_full("7"), 7)
        self.assertEqual(self._read_full("30"), 30)
        self.assertEqual(self._read_price("60"), 60)
        self.assertEqual(self._read_price("1440"), 1440)

    def test_existing_custom_intervals_are_preserved(self):
        self.assertEqual(self._read_price("90"), 90)
        self.assertEqual(self._read_full("10"), 10)
        self.assertEqual(self._read_full("61"), 61)

    def test_persisted_custom_cadences_form_real_triggers_without_rewriting(self):
        import datetime
        from apscheduler.triggers.interval import IntervalTrigger

        engine, db = _sqlite_db()
        Session = sessionmaker(bind=engine)
        try:
            for key, stored, unit, reader in (
                ("price_sync_interval_minutes", "90", "minutes",
                 scheduler_module._get_price_sync_interval_minutes),
                ("full_sync_interval_days", "10", "days",
                 scheduler_module._get_full_sync_interval_days),
            ):
                with self.subTest(key=key):
                    db.add(Setting(key=key, value=stored))
                    db.commit()
                    with patch("database.SessionLocal", Session):
                        interval = reader()
                    trigger = IntervalTrigger(**{unit: interval})
                    self.assertEqual(
                        trigger.interval, datetime.timedelta(**{unit: int(stored)})
                    )
                    db.expire_all()
                    self.assertEqual(db.get(Setting, key).value, stored)
        finally:
            db.close()
            engine.dispose()

    def test_unsafe_stored_values_fall_back_with_a_warning(self):
        for stored in (0, "-5", "abc", "", "1.5", "9" * 100):
            with self.subTest(kind="full", stored=stored):
                with self.assertLogs("services.scheduler", level="WARNING") as logs:
                    self.assertEqual(
                        self._read_full(stored), DEFAULT_FULL_SYNC_INTERVAL_DAYS
                    )
                self.assertTrue(
                    any("Ignoring invalid stored" in line for line in logs.output)
                )
            with self.subTest(kind="price", stored=stored):
                with self.assertLogs("services.scheduler", level="WARNING") as logs:
                    self.assertEqual(
                        self._read_price(stored), DEFAULT_PRICE_SYNC_INTERVAL_MINUTES
                    )
                self.assertTrue(
                    any("Ignoring invalid stored" in line for line in logs.output)
                )


if __name__ == "__main__":
    unittest.main()
