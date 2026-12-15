"""Telegram bot tokens stay out of logs and out of settings responses.

The Bot API puts the token in the request URL, so httpx's request log and any
exception text are enough to persist it. These tests pin the redaction boundary
at the producers and handlers that actually emit, pin that an
environment-provided token is reported as a source rather than a value, and pin
that existing stored credentials remain effective until explicitly cleared.
"""

import io
import logging
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

# Resolve the signing key before services.auth is imported, so importing the
# application graph does not try to write the container's auth directory.
os.environ.setdefault("JWT_SECRET_KEY", "unit-test-telegram-redaction-key")

try:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    API_TEST_DEPS_AVAILABLE = True
except ModuleNotFoundError:  # pragma: no cover - lightweight environments
    API_TEST_DEPS_AVAILABLE = False


class LogRedactionTests(unittest.TestCase):
    def test_telegram_token_is_removed_from_a_bot_api_url(self):
        from services.log_redaction import redact_telegram_tokens

        message = (
            "HTTP Request: POST https://api.telegram.org/bot123456:AAH-secret_/"
            "sendMessage \"HTTP/1.1 400 Bad Request\""
        )
        redacted = redact_telegram_tokens(message)
        self.assertNotIn("AAH-secret_", redacted)
        self.assertIn("api.telegram.org/bot<redacted>/sendMessage", redacted)

    def test_filter_redacts_record_message_and_arguments(self):
        from services.log_redaction import (
            TelegramTokenRedactionFilter,
            redact_telegram_tokens,
        )

        record = logging.LogRecord(
            "httpx",
            logging.INFO,
            __file__,
            1,
            "POST %s failed: %s",
            (
                "https://api.telegram.org/bot1:super-secret/sendMessage",
                "https://api.telegram.org/bot2:other-secret/getMe",
            ),
            None,
        )
        TelegramTokenRedactionFilter().filter(record)
        rendered = record.getMessage()
        self.assertNotIn("super-secret", rendered)
        self.assertNotIn("other-secret", rendered)
        self.assertEqual(rendered.count("<redacted>"), 2)
        self.assertEqual(redact_telegram_tokens("no url here"), "no url here")

    def test_filter_redacts_an_httpx_url_object_argument(self):
        # httpx logs `request.url` (an httpx.URL), not a string; a filter that
        # only handled string arguments left the producer that actually leaks it.
        import httpx

        from services.log_redaction import TelegramTokenRedactionFilter

        record = logging.LogRecord(
            "httpx",
            logging.INFO,
            __file__,
            1,
            'HTTP Request: %s %s "HTTP/%s %d %s"',
            (
                "POST",
                httpx.URL("https://api.telegram.org/bot9:producer-secret/sendMessage"),
                "1.1",
                400,
                "Bad Request",
            ),
            None,
        )
        TelegramTokenRedactionFilter().filter(record)
        rendered = record.getMessage()
        self.assertNotIn("producer-secret", rendered)
        self.assertIn("api.telegram.org/bot<redacted>/sendMessage", rendered)

    @unittest.skipUnless(
        API_TEST_DEPS_AVAILABLE, "httpx is not installed in this lightweight test environment"
    )
    def test_httpx_producer_is_redacted_at_the_handler(self):
        # End-to-end at the real producer: httpx logs the request URL through the
        # `httpx` logger. This fails if the filter is only attached to handlers
        # that happened to exist when it was installed.
        import httpx

        from services.log_redaction import install_telegram_log_redaction

        install_telegram_log_redaction()
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger = logging.getLogger("httpx")
        previous_level = logger.level
        logger.setLevel(logging.INFO)
        logger.addHandler(handler)
        try:
            transport = httpx.MockTransport(
                lambda request: httpx.Response(200, json={"ok": True})
            )
            with httpx.Client(transport=transport) as client:
                client.post(
                    "https://api.telegram.org/bot5:producer-secret/sendMessage",
                    json={},
                )
        finally:
            logger.removeHandler(handler)
            logger.setLevel(previous_level)

        output = stream.getvalue()
        self.assertIn("HTTP Request", output)
        self.assertNotIn("producer-secret", output)
        self.assertIn("api.telegram.org/bot<redacted>/sendMessage", output)

    def test_debug_file_handler_redacts_a_bot_token(self):
        from services import debug_logging

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "debug.log"
            with patch.object(debug_logging, "DEBUG_LOG_PATH", path):
                debug_logging.configure_debug_logging(True)
                try:
                    logging.getLogger("services.telegram").error(
                        "POST https://api.telegram.org/bot7:file-secret/sendMessage"
                    )
                finally:
                    debug_logging.configure_debug_logging(False)
            content = path.read_text(encoding="utf-8")

        self.assertNotIn("file-secret", content)
        self.assertIn("api.telegram.org/bot<redacted>/sendMessage", content)

    def test_send_message_logs_only_the_exception_class(self):
        from services import telegram

        class _FailingClient:
            def __init__(self, *args, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def post(self, url, json=None):
                raise RuntimeError(f"request to {url} failed with a token")

        with patch.object(
            telegram,
            "_get_telegram_credentials",
            return_value=("123456:bot-secret", "-100123456789"),
        ), patch.object(telegram.httpx, "Client", _FailingClient):
            with self.assertLogs("services.telegram", level="ERROR") as captured:
                self.assertFalse(telegram.send_message("hello"))

        output = "\n".join(captured.output)
        self.assertNotIn("bot-secret", output)
        self.assertNotIn("api.telegram.org", output)
        self.assertIn("RuntimeError", output)


@unittest.skipUnless(API_TEST_DEPS_AVAILABLE, "FastAPI/httpx are not installed")
class TelegramEnvironmentSettingsTests(unittest.TestCase):
    ENV_TOKEN = "123456789:environment-token"
    ENV_CHAT_ID = "-100987654321"

    def setUp(self):
        from database import Base
        from models import User

        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()

        self.admin = User(username="admin", hashed_password="x", role="admin")
        self.trainer = User(username="trainer", hashed_password="x", role="trainer")
        self.db.add_all([self.admin, self.trainer])
        self.db.commit()

        from api.auth import get_current_user
        from api.settings import router as settings_router
        from database import get_db

        app = FastAPI()
        app.include_router(settings_router, prefix="/api/settings")
        app.dependency_overrides[get_current_user] = lambda: self.admin
        app.dependency_overrides[get_db] = lambda: self.db
        self.app = app
        self.client = TestClient(app)

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def _environment(self):
        return patch.dict(
            os.environ,
            {
                "TELEGRAM_BOT_TOKEN": self.ENV_TOKEN,
                "TELEGRAM_CHAT_ID": self.ENV_CHAT_ID,
            },
        )

    def _add_user_setting(self, key, value):
        from models import UserSetting

        self.db.add(UserSetting(user_id=self.admin.id, key=key, value=value))
        self.db.commit()

    def test_environment_values_are_not_returned_by_settings(self):
        with self._environment():
            response = self.client.get("/api/settings/")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertNotIn("telegram_bot_token", body)
        self.assertNotIn(self.ENV_TOKEN, response.text)
        self.assertNotEqual(body.get("telegram_chat_id"), self.ENV_CHAT_ID)
        self.assertEqual(body["telegram_bot_token_source"], "environment")
        self.assertEqual(body["telegram_chat_id_source"], "environment")

    def test_environment_copied_into_admin_settings_is_still_withheld(self):
        # The startup migration copies environment credentials into the admin's
        # user_settings rows; that copy must not turn into an API value.
        self._add_user_setting("telegram_bot_token", self.ENV_TOKEN)
        self._add_user_setting("telegram_chat_id", self.ENV_CHAT_ID)

        with self._environment():
            response = self.client.get("/api/settings/")

        body = response.json()
        self.assertNotIn("telegram_bot_token", body)
        self.assertNotIn(self.ENV_TOKEN, response.text)
        self.assertNotEqual(body.get("telegram_chat_id"), self.ENV_CHAT_ID)
        self.assertNotIn(self.ENV_CHAT_ID, response.text)
        self.assertEqual(body["telegram_bot_token_source"], "user")
        self.assertEqual(body["telegram_chat_id_source"], "user")
        with self._environment():
            self.assertTrue(self.client.get("/api/settings/telegram_status").json()["configured"])

    def test_a_marked_personal_value_overrides_the_environment(self):
        self._add_user_setting("telegram_bot_token", "555:personal-token")
        self._add_user_setting("telegram_bot_token_origin", "user")
        self._add_user_setting("telegram_chat_id", "-100555")
        self._add_user_setting("telegram_chat_id_origin", "user")

        with self._environment():
            response = self.client.get("/api/settings/")

        body = response.json()
        self.assertEqual(body["telegram_bot_token"], "555:personal-token")
        self.assertEqual(body["telegram_chat_id"], "-100555")
        self.assertEqual(body["telegram_bot_token_source"], "user")
        self.assertEqual(body["telegram_chat_id_source"], "user")

    def test_an_unmarked_stored_value_is_preserved_on_upgrade(self):
        # Old startup copies and deliberate settings cannot be distinguished.
        self._add_user_setting("telegram_bot_token", "999:old-environment")
        self._add_user_setting("telegram_chat_id", "-100old")

        with self._environment():
            response = self.client.get("/api/settings/")
            token_response = self.client.get("/api/settings/telegram_bot_token")

        body = response.json()
        self.assertEqual(body["telegram_bot_token"], "999:old-environment")
        self.assertEqual(body["telegram_chat_id"], "-100old")
        self.assertEqual(body["telegram_bot_token_source"], "user")
        self.assertEqual(body["telegram_chat_id_source"], "user")
        self.assertEqual(token_response.json()["source"], "user")

    def test_saving_a_personal_value_marks_it_and_overrides_the_environment(self):
        from models import UserSetting

        with self._environment():
            token_response = self.client.post(
                "/api/settings/telegram_bot_token", json={"value": "555:personal"}
            )
            chat_response = self.client.post(
                "/api/settings/telegram_chat_id", json={"value": "-100555"}
            )
            settings_response = self.client.get("/api/settings/")

        self.assertEqual(token_response.status_code, 200)
        self.assertEqual(chat_response.status_code, 200)
        body = settings_response.json()
        self.assertEqual(body["telegram_bot_token"], "555:personal")
        self.assertEqual(body["telegram_chat_id"], "-100555")
        self.assertEqual(body["telegram_bot_token_source"], "user")

        origins = {
            row.key: row.value
            for row in self.db.query(UserSetting).filter(
                UserSetting.user_id == self.admin.id,
                UserSetting.key.like("telegram_%_origin"),
            )
        }
        self.assertEqual(origins["telegram_bot_token_origin"], "user")
        self.assertEqual(origins["telegram_chat_id_origin"], "user")

    def test_put_settings_also_marks_a_personal_value(self):
        from models import UserSetting

        with self._environment():
            response = self.client.put(
                "/api/settings/", json={"telegram_bot_token": "555:personal-put"}
            )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["telegram_bot_token"], "555:personal-put")
        self.assertEqual(body["telegram_bot_token_source"], "user")
        origin = self.db.query(UserSetting).filter(
            UserSetting.user_id == self.admin.id,
            UserSetting.key == "telegram_bot_token_origin",
        ).first()
        self.assertIsNotNone(origin)
        self.assertEqual(origin.value, "user")

    def test_clearing_a_saved_value_restores_the_environment(self):
        self._add_user_setting("telegram_bot_token", "555:personal")
        self._add_user_setting("telegram_bot_token_origin", "user")

        with self._environment():
            self.client.post("/api/settings/telegram_bot_token", json={"value": ""})
            response = self.client.get("/api/settings/")

        body = response.json()
        self.assertNotIn("telegram_bot_token", body)
        self.assertEqual(body["telegram_bot_token_source"], "environment")

    def test_switching_each_field_preserves_the_other_legacy_override(self):
        from services.telegram import _get_telegram_credentials

        self._add_user_setting("telegram_bot_token", "555:legacy")
        self._add_user_setting("telegram_chat_id", "-100555")
        with self._environment():
            self.client.post("/api/settings/telegram_bot_token", json={"value": ""}).raise_for_status()
            self.assertEqual(_get_telegram_credentials(self.db, self.admin.id), (self.ENV_TOKEN, "-100555"))
            self.assertEqual(self.client.get("/api/settings/telegram_chat_id").json()["source"], "user")
            self.client.post("/api/settings/telegram_chat_id", json={"value": ""}).raise_for_status()
            self.assertEqual(_get_telegram_credentials(self.db, self.admin.id), (self.ENV_TOKEN, self.ENV_CHAT_ID))

    def test_clearing_override_without_server_configuration_unconfigures_it(self):
        self._add_user_setting("telegram_bot_token", "555:legacy")
        self._add_user_setting("telegram_chat_id", "-100555")
        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": ""}):
            self.client.post("/api/settings/telegram_bot_token", json={"value": ""}).raise_for_status()
            self.assertFalse(self.client.get("/api/settings/telegram_status").json()["configured"])
            self.assertEqual(self.client.get("/api/settings/telegram_chat_id").json()["value"], "-100555")

    def test_internal_origin_keys_cannot_be_written(self):
        post = self.client.post(
            "/api/settings/telegram_bot_token_origin", json={"value": "user"}
        )
        put = self.client.put(
            "/api/settings/", json={"telegram_bot_token_origin": "user"}
        )
        self.assertEqual(post.status_code, 422)
        self.assertEqual(put.status_code, 422)

    def test_get_setting_explains_an_environment_value_without_revealing_it(self):
        with self._environment():
            response = self.client.get("/api/settings/telegram_bot_token")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["value"], "")
        self.assertEqual(body["source"], "environment")
        self.assertNotIn(self.ENV_TOKEN, response.text)

    def test_get_setting_explains_an_environment_chat_id_without_revealing_it(self):
        with self._environment():
            response = self.client.get("/api/settings/telegram_chat_id")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["value"], "")
        self.assertEqual(body["source"], "environment")
        self.assertNotIn(self.ENV_CHAT_ID, response.text)

    def test_telegram_status_reports_environment_credentials_as_configured(self):
        with self._environment():
            response = self.client.get("/api/settings/telegram_status")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"configured": True})

    def test_telegram_status_stays_false_without_credentials(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TELEGRAM_BOT_TOKEN", None)
            os.environ.pop("TELEGRAM_CHAT_ID", None)
            response = self.client.get("/api/settings/telegram_status")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"configured": False})

    def test_non_admin_does_not_receive_the_environment_credentials(self):
        from api.auth import get_current_user

        self.app.dependency_overrides[get_current_user] = lambda: self.trainer
        try:
            with self._environment():
                response = self.client.get("/api/settings/")
        finally:
            self.app.dependency_overrides[get_current_user] = lambda: self.admin

        body = response.json()
        self.assertNotIn("telegram_bot_token", body)
        self.assertNotIn(self.ENV_TOKEN, response.text)
        self.assertNotEqual(body.get("telegram_chat_id"), self.ENV_CHAT_ID)
        self.assertNotIn("telegram_bot_token_source", body)
        self.assertNotIn("telegram_chat_id_source", body)


@unittest.skipUnless(API_TEST_DEPS_AVAILABLE, "FastAPI/httpx are not installed")
class TelegramCredentialResolutionTests(unittest.TestCase):
    ENV_TOKEN = "123456789:environment-token"
    ENV_CHAT_ID = "-100987654321"

    def setUp(self):
        from database import Base
        from models import User

        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()
        self.admin = User(username="admin", hashed_password="x", role="admin")
        self.trainer = User(username="trainer", hashed_password="x", role="trainer")
        self.db.add_all([self.admin, self.trainer])
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def _environment(self):
        return patch.dict(
            os.environ,
            {
                "TELEGRAM_BOT_TOKEN": self.ENV_TOKEN,
                "TELEGRAM_CHAT_ID": self.ENV_CHAT_ID,
            },
        )

    def _add_user_setting(self, user_id, key, value):
        from models import UserSetting

        self.db.add(UserSetting(user_id=user_id, key=key, value=value))
        self.db.commit()

    def test_a_fresh_admin_uses_the_environment(self):
        # bootstrap_admin creates the first administrator after init_db ran, so
        # no per-user row exists yet. The user path must still resolve env values.
        from services.telegram import _get_telegram_credentials

        with self._environment():
            credentials = _get_telegram_credentials(self.db, self.admin.id)

        self.assertEqual(credentials, (self.ENV_TOKEN, self.ENV_CHAT_ID))

    def test_environment_credentials_send_through_the_real_httpx_client(self):
        import json
        import httpx
        from services import telegram
        from services.log_redaction import install_telegram_log_redaction

        captured = []
        def accept(request):
            captured.append(request)
            return httpx.Response(200, json={"ok": True})

        install_telegram_log_redaction()
        client = httpx.Client(transport=httpx.MockTransport(accept))
        with self._environment(), patch.object(telegram.httpx, "Client", return_value=client):
            with self.assertLogs("httpx", level="INFO") as logs:
                self.assertTrue(telegram.send_message("Synthetic notification", self.db, self.admin.id))
        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0].url.path, f"/bot{self.ENV_TOKEN}/sendMessage")
        self.assertEqual(json.loads(captured[0].content)["chat_id"], self.ENV_CHAT_ID)
        self.assertEqual(json.loads(captured[0].content)["text"], "Synthetic notification")
        self.assertNotIn(self.ENV_TOKEN, "\n".join(logs.output))
        self.assertIn("<redacted>", "\n".join(logs.output))

    def test_a_marked_personal_value_wins(self):
        from services.telegram import _get_telegram_credentials

        self._add_user_setting(self.admin.id, "telegram_bot_token", "555:personal")
        self._add_user_setting(self.admin.id, "telegram_bot_token_origin", "user")
        self._add_user_setting(self.admin.id, "telegram_chat_id", "-100555")
        self._add_user_setting(self.admin.id, "telegram_chat_id_origin", "user")

        with self._environment():
            credentials = _get_telegram_credentials(self.db, self.admin.id)

        self.assertEqual(credentials, ("555:personal", "-100555"))

    def test_an_unmarked_value_survives_a_rotated_environment(self):
        from services.telegram import _get_telegram_credentials

        self._add_user_setting(self.admin.id, "telegram_bot_token", "999:old-environment")
        self._add_user_setting(self.admin.id, "telegram_chat_id", "-100old")

        with self._environment():
            credentials = _get_telegram_credentials(self.db, self.admin.id)

        self.assertEqual(credentials, ("999:old-environment", "-100old"))

    def test_an_unmarked_value_is_used_when_the_environment_is_unset(self):
        from services.telegram import _get_telegram_credentials

        self._add_user_setting(self.admin.id, "telegram_bot_token", "555:stored")
        self._add_user_setting(self.admin.id, "telegram_chat_id", "-100555")

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TELEGRAM_BOT_TOKEN", None)
            os.environ.pop("TELEGRAM_CHAT_ID", None)
            credentials = _get_telegram_credentials(self.db, self.admin.id)

        self.assertEqual(credentials, ("555:stored", "-100555"))

    def test_a_trainer_does_not_use_the_admin_environment(self):
        from services.telegram import _get_telegram_credentials

        with self._environment():
            credentials = _get_telegram_credentials(self.db, self.trainer.id)

        self.assertEqual(credentials, ("", ""))

    def test_system_level_uses_the_environment(self):
        from services.telegram import _get_telegram_credentials

        with self._environment():
            credentials = _get_telegram_credentials(self.db, None)

        self.assertEqual(credentials, (self.ENV_TOKEN, self.ENV_CHAT_ID))


@unittest.skipUnless(API_TEST_DEPS_AVAILABLE, "FastAPI/httpx are not installed")
class AdminSettingsMigrationTests(unittest.TestCase):
    def setUp(self):
        from database import Base
        from models import User

        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()
        self.admin = User(username="admin", hashed_password="x", role="admin")
        self.db.add(self.admin)
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def _user_settings(self, key):
        from models import UserSetting

        return self.db.query(UserSetting).filter(
            UserSetting.user_id == self.admin.id,
            UserSetting.key == key,
        ).all()

    def test_environment_telegram_credentials_are_not_copied(self):
        from database import migrate_admin_user_settings

        with patch.dict(
            os.environ,
            {
                "TELEGRAM_BOT_TOKEN": "123:environment",
                "TELEGRAM_CHAT_ID": "-100environment",
                "GEMINI_API_KEY": "gemini-environment",
            },
            clear=False,
        ):
            self.assertTrue(migrate_admin_user_settings(self.db))

        self.assertEqual(self._user_settings("telegram_bot_token"), [])
        self.assertEqual(self._user_settings("telegram_chat_id"), [])
        # The scanner still reads its key only from the user row.
        self.assertEqual(
            [row.value for row in self._user_settings("gemini_api_key")],
            ["gemini-environment"],
        )

    def test_a_legacy_global_telegram_value_is_still_copied(self):
        from database import migrate_admin_user_settings
        from models import Setting

        self.db.add(Setting(key="telegram_bot_token", value="global-token"))
        self.db.commit()

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TELEGRAM_BOT_TOKEN", None)
            os.environ.pop("TELEGRAM_CHAT_ID", None)
            self.assertTrue(migrate_admin_user_settings(self.db))

        self.assertEqual(
            [row.value for row in self._user_settings("telegram_bot_token")],
            ["global-token"],
        )


if __name__ == "__main__":
    unittest.main()
