import unittest
import datetime
import os
import stat
import tempfile
from unittest.mock import patch

# Resolve the signing key before services.auth is imported, so importing the
# application graph does not try to write an auth directory under /app.
os.environ.setdefault("JWT_SECRET_KEY", "unit-test-bootstrap-admin-key")

try:
    from fastapi import Depends, FastAPI, HTTPException
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from api.auth import (
        UpdateUserRequest,
        change_username,
        delete_user,
        get_current_user,
        update_user,
    )
    from database import Base, get_db
    from models import Card, Trade, TradeItem, User, UserSetting
    from services.auth import (
        INITIAL_ADMIN_PASSWORD_FILENAME,
        bootstrap_admin,
        create_access_token,
        hash_password,
        verify_password,
    )

    API_TEST_DEPS_AVAILABLE = True
except ModuleNotFoundError:
    API_TEST_DEPS_AVAILABLE = False


@unittest.skipUnless(API_TEST_DEPS_AVAILABLE, "Backend dependencies are not installed in this lightweight test environment")
class AuthAdminSafetyTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        Session = sessionmaker(bind=engine)
        self.db = Session()
        self.admin = User(username="admin", hashed_password=hash_password("x"), role="admin", is_active=True)
        self.db.add(self.admin)
        self.db.commit()
        self.db.refresh(self.admin)

    def tearDown(self):
        self.db.close()

    def test_cannot_deactivate_only_active_admin(self):
        with self.assertRaises(HTTPException) as exc:
            update_user(
                self.admin.id,
                UpdateUserRequest(is_active=False),
                current_user=self.admin,
                db=self.db,
            )

        self.assertEqual(exc.exception.status_code, 400)
        self.assertEqual(exc.exception.detail, "At least one active admin account is required")
        self.db.refresh(self.admin)
        self.assertTrue(self.admin.is_active)

    def test_cannot_demote_only_active_admin(self):
        with self.assertRaises(HTTPException) as exc:
            update_user(
                self.admin.id,
                UpdateUserRequest(role="trainer"),
                current_user=self.admin,
                db=self.db,
            )

        self.assertEqual(exc.exception.status_code, 400)
        self.db.refresh(self.admin)
        self.assertEqual(self.admin.role, "admin")

    def test_can_deactivate_admin_when_another_active_admin_remains(self):
        second_admin = User(username="misty", hashed_password=hash_password("x"), role="admin", is_active=True)
        self.db.add(second_admin)
        self.db.commit()
        self.db.refresh(second_admin)

        result = update_user(
            second_admin.id,
            UpdateUserRequest(is_active=False),
            current_user=self.admin,
            db=self.db,
        )

        self.assertFalse(result["is_active"])
        self.db.refresh(second_admin)
        self.assertFalse(second_admin.is_active)
        self.db.refresh(self.admin)
        self.assertTrue(self.admin.is_active)

    def test_can_demote_admin_when_another_active_admin_remains(self):
        second_admin = User(username="misty", hashed_password=hash_password("x"), role="admin", is_active=True)
        self.db.add(second_admin)
        self.db.commit()
        self.db.refresh(second_admin)

        result = update_user(
            second_admin.id,
            UpdateUserRequest(role="trainer"),
            current_user=self.admin,
            db=self.db,
        )

        self.assertEqual(result["role"], "trainer")
        self.db.refresh(second_admin)
        self.assertEqual(second_admin.role, "trainer")
        self.db.refresh(self.admin)
        self.assertEqual(self.admin.role, "admin")
        self.assertTrue(self.admin.is_active)

    def test_can_update_only_active_admin_without_removing_admin_access(self):
        result = update_user(
            self.admin.id,
            UpdateUserRequest(username="owner"),
            current_user=self.admin,
            db=self.db,
        )

        self.assertEqual(result["username"], "owner")
        self.db.refresh(self.admin)
        self.assertEqual(self.admin.username, "owner")
        self.assertEqual(self.admin.role, "admin")
        self.assertTrue(self.admin.is_active)

    def test_public_profile_url_tracks_self_service_trainer_name_change(self):
        self.admin.username = "Owner"
        self.admin.public_handle = "owner"
        self.admin.is_profile_public = True
        self.db.commit()

        result = change_username({"username": "Owner Name"}, current_user=self.admin, db=self.db)

        self.assertEqual(result["username"], "Owner Name")
        self.db.refresh(self.admin)
        self.assertEqual(self.admin.public_handle, "owner-name")

    def test_admin_user_edit_keeps_public_profile_url_in_sync(self):
        trainer = User(
            username="Misty",
            hashed_password="x",
            role="trainer",
            is_active=True,
            public_handle="misty",
            is_profile_public=True,
        )
        self.db.add(trainer)
        self.db.commit()

        update_user(
            trainer.id,
            UpdateUserRequest(username="Misty Waterflower"),
            current_user=self.admin,
            db=self.db,
        )

        self.db.refresh(trainer)
        self.assertEqual(trainer.public_handle, "misty-waterflower")

    def test_invalid_public_trainer_name_change_is_rejected(self):
        self.admin.username = "Owner"
        self.admin.public_handle = "owner"
        self.admin.is_profile_public = True
        self.db.commit()

        with self.assertRaises(HTTPException) as exc:
            change_username({"username": "🔥🔥"}, current_user=self.admin, db=self.db)

        self.assertEqual(exc.exception.status_code, 422)
        self.db.refresh(self.admin)
        self.assertEqual(self.admin.username, "Owner")
        self.assertEqual(self.admin.public_handle, "owner")

    def test_delete_user_removes_trade_history_and_owned_manual_cards(self):
        trainer = User(username="brock", hashed_password="x", role="trainer", is_active=True)
        self.db.add(trainer)
        self.db.commit()
        self.db.refresh(trainer)
        card = Card(
            id="custom-brock-card",
            name="Brock's card",
            is_custom=True,
            custom_owner_id=trainer.id,
            lang="en",
        )
        trade = Trade(
            user_id=trainer.id,
            partner_name="Misty",
            trade_date=datetime.date(2026, 8, 10),
        )
        self.db.add_all([card, trade])
        self.db.flush()
        card_id = card.id
        self.db.add(TradeItem(
            trade_id=trade.id,
            user_id=trainer.id,
            direction="incoming",
            card_id=card.id,
            quantity=1,
            value_per_card=5,
            value_total=5,
            card_name=card.name,
        ))
        self.db.commit()

        with patch("services.scan_trace.revoke_user_traces"):
            result = delete_user(trainer.id, current_user=self.admin, db=self.db)

        self.assertEqual(result, {"message": "User deleted"})
        self.assertIsNone(self.db.query(User).filter(User.id == trainer.id).first())
        self.assertEqual(self.db.query(Trade).filter(Trade.user_id == trainer.id).count(), 0)
        self.assertEqual(self.db.query(TradeItem).filter(TradeItem.user_id == trainer.id).count(), 0)
        self.assertIsNone(self.db.query(Card).filter(Card.id == card_id).first())


@unittest.skipUnless(API_TEST_DEPS_AVAILABLE, "Backend dependencies are not installed in this lightweight test environment")
class BootstrapAdminTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()

    def tearDown(self):
        self.db.close()

    def test_first_start_imports_the_gemini_environment_key_once(self):
        env = {
            "ADMIN_USERNAME": "admin",
            "ADMIN_PASSWORD": "test-password",
            "ADMIN_BOOTSTRAP_LOG": "false",
            "GEMINI_API_KEY": "  first-start-key  ",
        }
        with patch.dict(os.environ, env):
            bootstrap_admin(self.db)
            bootstrap_admin(self.db)

        admin = self.db.query(User).filter(User.role == "admin").one()
        settings = self.db.query(UserSetting).filter(
            UserSetting.user_id == admin.id,
            UserSetting.key == "gemini_api_key",
        ).all()
        self.assertEqual(len(settings), 1)
        self.assertEqual(settings[0].value, "first-start-key")

    def test_configured_password_is_not_logged(self):
        env = {
            "ADMIN_USERNAME": "admin",
            "ADMIN_PASSWORD": "configured-password",
            "ADMIN_BOOTSTRAP_LOG": "true",
            "GEMINI_API_KEY": "",
        }
        with patch.dict(os.environ, env), self.assertLogs("services.auth", level="INFO") as captured:
            bootstrap_admin(self.db)

        output = "\n".join(captured.output)
        self.assertNotIn("configured-password", output)
        self.assertIn("ADMIN_PASSWORD", output)
        admin = self.db.query(User).filter(User.role == "admin").one()
        self.assertFalse(admin.must_change_password)

    def test_generated_password_is_written_to_a_private_file_and_only_its_path_is_logged(self):
        with tempfile.TemporaryDirectory() as auth_dir:
            env = {
                "ADMIN_USERNAME": "admin",
                "ADMIN_BOOTSTRAP_LOG": "true",
                "AUTH_DIR": auth_dir,
                "GEMINI_API_KEY": "",
            }
            with patch.dict(os.environ, env):
                os.environ.pop("ADMIN_PASSWORD", None)
                with self.assertLogs("services.auth", level="INFO") as captured:
                    bootstrap_admin(self.db)

            path = os.path.join(auth_dir, INITIAL_ADMIN_PASSWORD_FILENAME)
            self.assertTrue(os.path.exists(path))
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            with open(path, encoding="utf-8") as handle:
                generated = handle.read().strip()
            self.assertTrue(generated)

            admin = self.db.query(User).filter(User.role == "admin").one()
            self.assertTrue(verify_password(generated, admin.hashed_password))
            self.assertTrue(admin.must_change_password)

            output = "\n".join(captured.output)
            self.assertIn(path, output)
            self.assertNotIn(generated, output)

    def test_existing_password_file_is_never_overwritten(self):
        from services.auth import _write_initial_admin_password

        with tempfile.TemporaryDirectory() as auth_dir:
            path = os.path.join(auth_dir, INITIAL_ADMIN_PASSWORD_FILENAME)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("existing-password\n")

            with patch.dict(os.environ, {"AUTH_DIR": auth_dir}):
                with self.assertRaises(FileExistsError):
                    _write_initial_admin_password("replacement-password")

            with open(path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "existing-password\n")

    def test_existing_password_file_is_left_untouched_and_fallback_explains_it(self):
        with tempfile.TemporaryDirectory() as auth_dir:
            path = os.path.join(auth_dir, INITIAL_ADMIN_PASSWORD_FILENAME)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("stale-password\n")

            env = {
                "ADMIN_USERNAME": "admin",
                "ADMIN_BOOTSTRAP_LOG": "true",
                "AUTH_DIR": auth_dir,
                "GEMINI_API_KEY": "",
            }
            with patch.dict(os.environ, env):
                os.environ.pop("ADMIN_PASSWORD", None)
                with self.assertLogs("services.auth", level="INFO") as captured:
                    bootstrap_admin(self.db)

            with open(path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "stale-password\n")

            output = "\n".join(captured.output)
            self.assertIn("does not contain the password generated for this account", output)
            fallback = next(
                line for line in captured.output if "Initial admin password: " in line
            )
            generated = fallback.split("Initial admin password: ", 1)[1].strip()

            admin = self.db.query(User).filter(User.role == "admin").one()
            self.assertTrue(admin.must_change_password)
            self.assertFalse(verify_password("stale-password", admin.hashed_password))
            self.assertTrue(verify_password(generated, admin.hashed_password))

    def test_existing_password_file_with_bootstrap_log_false_keeps_the_file_and_hides_the_password(self):
        with tempfile.TemporaryDirectory() as auth_dir:
            path = os.path.join(auth_dir, INITIAL_ADMIN_PASSWORD_FILENAME)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("stale-password\n")

            env = {
                "ADMIN_USERNAME": "admin",
                "ADMIN_BOOTSTRAP_LOG": "false",
                "AUTH_DIR": auth_dir,
                "GEMINI_API_KEY": "",
            }
            with patch.dict(os.environ, env):
                os.environ.pop("ADMIN_PASSWORD", None)
                with self.assertLogs("services.auth", level="INFO") as captured:
                    bootstrap_admin(self.db)

            with open(path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "stale-password\n")

            output = "\n".join(captured.output)
            self.assertIn("does not contain the password generated for this account", output)
            self.assertNotIn("Initial admin password: ", output)
            self.assertIn("set_admin_password", output)
            admin = self.db.query(User).filter(User.role == "admin").one()
            self.assertTrue(admin.must_change_password)
            self.assertFalse(verify_password("stale-password", admin.hashed_password))


    def test_generated_password_falls_back_to_the_log_when_the_file_cannot_be_written(self):
        env = {
            "ADMIN_USERNAME": "admin",
            "ADMIN_BOOTSTRAP_LOG": "true",
            "GEMINI_API_KEY": "",
        }
        with patch.dict(os.environ, env), patch(
            "services.auth._write_initial_admin_password",
            side_effect=OSError("read-only auth directory"),
        ):
            os.environ.pop("ADMIN_PASSWORD", None)
            with self.assertLogs("services.auth", level="INFO") as captured:
                bootstrap_admin(self.db)

        output = "\n".join(captured.output)
        self.assertIn("Initial admin password: ", output)
        admin = self.db.query(User).filter(User.role == "admin").one()
        self.assertTrue(admin.must_change_password)

    def test_bootstrap_log_false_suppresses_the_generated_password_fallback(self):
        env = {
            "ADMIN_USERNAME": "admin",
            "ADMIN_BOOTSTRAP_LOG": "false",
            "GEMINI_API_KEY": "",
        }
        with patch.dict(os.environ, env), patch(
            "services.auth._write_initial_admin_password",
            side_effect=OSError("read-only auth directory"),
        ):
            os.environ.pop("ADMIN_PASSWORD", None)
            with self.assertLogs("services.auth", level="INFO") as captured:
                bootstrap_admin(self.db)

        output = "\n".join(captured.output)
        self.assertNotIn("Initial admin password: ", output)
        self.assertIn("set_admin_password", output)


@unittest.skipUnless(API_TEST_DEPS_AVAILABLE, "Backend dependencies are not installed in this lightweight test environment")
class MalformedBearerTokenTests(unittest.TestCase):
    def test_a_signed_token_with_a_non_numeric_subject_is_a_401(self):
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(engine)
        db = sessionmaker(bind=engine)()

        app = FastAPI()

        @app.get("/probe")
        def probe(current_user=Depends(get_current_user)):
            return {"id": current_user.id}

        app.dependency_overrides[get_db] = lambda: db
        client = TestClient(app)

        token = create_access_token({"sub": "not-a-number"})
        response = client.get("/probe", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(response.status_code, 401)
        db.close()


if __name__ == "__main__":
    unittest.main()
