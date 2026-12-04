import unittest

try:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from fastapi import HTTPException

    from api.settings import _get_user_settings, update_settings
    from api.sets import MarkSetsSeenRequest, mark_sets_seen
    from database import Base
    from models import Set, Setting, User, UserSetting

    SETTINGS_TEST_DEPS_AVAILABLE = True
except ModuleNotFoundError:
    SETTINGS_TEST_DEPS_AVAILABLE = False


@unittest.skipUnless(SETTINGS_TEST_DEPS_AVAILABLE, "Backend dependencies are not installed in this lightweight test environment")
class SetOverviewSettingsTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()

        self.user = User(username="ash", hashed_password="x", role="trainer", is_active=True)
        self.other_user = User(username="misty", hashed_password="x", role="trainer", is_active=True)
        self.db.add_all([self.user, self.other_user])
        self.db.commit()
        self.db.refresh(self.user)
        self.db.refresh(self.other_user)

    def tearDown(self):
        self.db.close()

    def test_offline_preference_rejects_a_late_write_from_an_older_revision(self):
        from types import SimpleNamespace
        self.assertEqual(_get_user_settings(self.db, self.user.id)["offline_collection_revision"], "0")
        request = SimpleNamespace(headers={"x-offline-preference-revision": "0"})
        saved = update_settings({"offline_collection_enabled": "false"}, db=self.db, current_user=self.user, request=request)
        self.assertEqual(saved["offline_collection_revision"], "1")
        with self.assertRaises(HTTPException) as error:
            update_settings({"offline_collection_enabled": "true"}, db=self.db, current_user=self.user, request=request)
        self.assertEqual(error.exception.status_code, 409)
        self.db.rollback()
        self.assertEqual(_get_user_settings(self.db, self.user.id)["offline_collection_enabled"], "false")
        self.assertEqual(_get_user_settings(self.db, self.other_user.id)["offline_collection_revision"], "0")
        with self.assertRaises(HTTPException):
            update_settings({"offline_collection_revision": "0"}, db=self.db, current_user=self.user)

    def test_set_overview_settings_have_safe_defaults(self):
        settings = _get_user_settings(self.db, self.user.id)

        self.assertEqual(settings["set_overview_filters"], "{}")
        self.assertEqual(settings["hidden_set_ids"], "[]")
        self.assertEqual(settings["portfolio_display_mode"], "portfolio_value")

    def test_portfolio_display_mode_is_per_user_and_validated(self):
        update_settings(
            {"portfolio_display_mode": "capital_invested"},
            db=self.db,
            current_user=self.user,
        )

        self.assertEqual(
            _get_user_settings(self.db, self.user.id)["portfolio_display_mode"],
            "capital_invested",
        )
        self.assertEqual(
            _get_user_settings(self.db, self.other_user.id)["portfolio_display_mode"],
            "portfolio_value",
        )

        with self.assertRaises(HTTPException) as context:
            update_settings(
                {"portfolio_display_mode": "cash_flow"},
                db=self.db,
                current_user=self.user,
            )

        self.assertEqual(context.exception.status_code, 422)
        self.assertEqual(
            _get_user_settings(self.db, self.user.id)["portfolio_display_mode"],
            "capital_invested",
        )

    def test_offline_collection_downloads_default_off_and_are_per_user(self):
        self.assertEqual(_get_user_settings(self.db, self.user.id)["offline_collection_enabled"], "false")
        result = update_settings({"offline_collection_enabled": True}, db=self.db, current_user=self.user)
        self.assertEqual(result["offline_collection_enabled"], "true")
        self.assertEqual(_get_user_settings(self.db, self.user.id)["offline_collection_enabled"], "true")
        self.assertEqual(_get_user_settings(self.db, self.other_user.id)["offline_collection_enabled"], "false")
        result = update_settings({"offline_collection_enabled": False}, db=self.db, current_user=self.user)
        self.assertEqual(result["offline_collection_enabled"], "false")
        self.assertEqual(_get_user_settings(self.db, self.other_user.id)["offline_collection_enabled"], "false")
        self.assertEqual(self.db.query(Setting).filter(Setting.key == "offline_collection_enabled").count(), 0)

    def test_holo_rendering_preference_is_per_user_and_defaults_on(self):
        self.assertEqual(_get_user_settings(self.db, self.user.id)["holo_effects_enabled"], "true")

        update_settings(
            {"holo_effects_enabled": "true"},
            db=self.db,
            current_user=self.user,
        )

        self.assertEqual(_get_user_settings(self.db, self.user.id)["holo_effects_enabled"], "true")
        self.assertEqual(_get_user_settings(self.db, self.other_user.id)["holo_effects_enabled"], "true")
        self.assertEqual(self.db.query(Setting).filter(Setting.key == "holo_effects_enabled").count(), 0)
        self.assertEqual(self.db.query(UserSetting).filter(UserSetting.key == "holo_effects_enabled").count(), 1)

    def test_release_note_acknowledgement_is_per_user(self):
        update_settings({"release_notes_seen_version": "1.64.0"}, db=self.db, current_user=self.user)
        self.assertEqual(_get_user_settings(self.db, self.user.id)["release_notes_seen_version"], "1.64.0")
        self.assertNotIn("release_notes_seen_version", _get_user_settings(self.db, self.other_user.id))

    def test_explicit_holo_opt_out_is_preserved(self):
        update_settings({"holo_effects_enabled": "false"}, db=self.db, current_user=self.user)
        self.assertEqual(_get_user_settings(self.db, self.user.id)["holo_effects_enabled"], "false")
        self.assertEqual(_get_user_settings(self.db, self.other_user.id)["holo_effects_enabled"], "true")

    def test_set_overview_settings_are_per_user(self):
        update_settings({
            "set_overview_filters": '{"search":"charizard","sortBy":"name"}',
            "hidden_set_ids": '["sv1_en","sv2_de"]',
        }, db=self.db, current_user=self.user)

        user_settings = _get_user_settings(self.db, self.user.id)
        other_settings = _get_user_settings(self.db, self.other_user.id)

        self.assertEqual(user_settings["set_overview_filters"], '{"search":"charizard","sortBy":"name"}')
        self.assertEqual(user_settings["hidden_set_ids"], '["sv1_en","sv2_de"]')
        self.assertEqual(other_settings["set_overview_filters"], "{}")
        self.assertEqual(other_settings["hidden_set_ids"], "[]")
        self.assertEqual(self.db.query(Setting).filter(Setting.key == "hidden_set_ids").count(), 0)
        self.assertEqual(self.db.query(UserSetting).filter(UserSetting.key == "hidden_set_ids").count(), 1)

    def test_mark_sets_seen_can_target_visible_set_ids(self):
        self.db.add_all([
            Set(id="sv1_en", tcg_set_id="sv1", name="Visible", is_new=True, lang="en"),
            Set(id="sv2_en", tcg_set_id="sv2", name="Hidden", is_new=True, lang="en"),
        ])
        self.db.commit()

        mark_sets_seen(MarkSetsSeenRequest(set_ids=["sv1_en"]), db=self.db, current_user=self.user)

        self.assertFalse(self.db.query(Set).filter(Set.id == "sv1_en").one().is_new)
        self.assertTrue(self.db.query(Set).filter(Set.id == "sv2_en").one().is_new)

    def test_mark_sets_seen_without_body_keeps_existing_mark_all_behavior(self):
        self.db.add_all([
            Set(id="sv1_en", tcg_set_id="sv1", name="One", is_new=True, lang="en"),
            Set(id="sv2_en", tcg_set_id="sv2", name="Two", is_new=True, lang="en"),
        ])
        self.db.commit()

        mark_sets_seen(db=self.db, current_user=self.user)

        self.assertEqual(self.db.query(Set).filter(Set.is_new == True).count(), 0)


if __name__ == "__main__":
    unittest.main()
