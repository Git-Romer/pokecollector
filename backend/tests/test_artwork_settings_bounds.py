"""Artwork-only configuration cannot unbound work or break scheduler startup."""
import unittest
from unittest.mock import patch
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from database import Base
from models import Setting
from fastapi import HTTPException
from api.settings import _coerce_setting_value
from services import scheduler


class ArtworkSettingsBoundsTests(unittest.TestCase):
    def test_artwork_settings_reject_out_of_range_values(self):
        for key, maximum in (("artwork_sweep_batch_size", 40), ("artwork_sweep_interval_hours", 8760)):
            for value in (0, -1, maximum + 1, True, "1.5"):
                with self.subTest(key=key, value=value):
                    with self.assertRaises(HTTPException) as caught:
                        _coerce_setting_value(key, value)
                    self.assertEqual(caught.exception.status_code, 422)
            self.assertEqual(_coerce_setting_value(key, maximum), str(maximum))

    def test_invalid_stored_values_fall_back_without_changing_other_schedules(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        sessions = sessionmaker(bind=engine)
        try:
            with patch("database.SessionLocal", sessions):
                for batch, interval in (("41", "0"), ("-1", "-3"), ("bad", "999999999999999999999999")):
                    with sessions() as db:
                        db.query(Setting).delete()
                        db.add_all([Setting(key="artwork_sweep_batch_size", value=batch),
                                    Setting(key="artwork_sweep_interval_hours", value=interval),
                                    Setting(key="full_sync_interval_days", value="9"),
                                    Setting(key="price_sync_interval_minutes", value="45")])
                        db.commit()
                    with self.subTest(batch=batch, interval=interval):
                        self.assertEqual(scheduler._get_artwork_sweep_batch_size(), 40)
                        self.assertEqual(scheduler._get_artwork_sweep_interval_hours(), 6)
                        self.assertEqual(scheduler._get_full_sync_interval_days(), 9)
                        self.assertEqual(scheduler._get_price_sync_interval_minutes(), 45)
        finally:
            engine.dispose()
