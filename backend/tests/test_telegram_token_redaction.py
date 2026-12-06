"""Telegram bot tokens stay out of logs and out of settings responses.

The Bot API puts the token in the request URL, so httpx's request log and any
exception text are enough to persist it. These tests pin the redaction boundary
at the producers and handlers that actually emit, and pin that an
environment-provided token is reported as a source rather than a value.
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
        self.assertEqual(body["telegram_bot_token_source"], "environment")
        self.assertEqual(body["telegram_chat_id_source"], "environment")

    def test_a_saved_personal_value_overrides_the_environment(self):
        self._add_user_setting("telegram_bot_token", "555:personal-token")
        self._add_user_setting("telegram_chat_id", "-100555")

        with self._environment():
            response = self.client.get("/api/settings/")

        body = response.json()
        self.assertEqual(body["telegram_bot_token"], "555:personal-token")
        self.assertEqual(body["telegram_chat_id"], "-100555")
        self.assertNotIn("telegram_bot_token_source", body)
        self.assertNotIn("telegram_chat_id_source", body)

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


if __name__ == "__main__":
    unittest.main()
