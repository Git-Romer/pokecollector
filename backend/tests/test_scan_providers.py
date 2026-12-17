import asyncio
import base64
import io
import os
import unittest
from contextlib import nullcontext
from unittest.mock import patch

try:
    import httpx
    from fastapi import HTTPException
    from PIL import Image
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from database import Base
    from models import User, UserSetting
    from services.scan_providers import (
        ANTHROPIC,
        ANTHROPIC_API_KEY_HELP_URL,
        ANTHROPIC_MAX_IMAGE_BYTES,
        ANTHROPIC_MESSAGES_URL,
        DEFAULT_OPENAI_BASE_URL,
        DEFAULT_SCANNER_REQUEST_TIMEOUT_SECONDS,
        GEMINI,
        OPENAI,
        SCANNER_CUSTOM_MODEL_SETTINGS,
        SCANNER_REQUEST_TIMEOUT_SETTINGS,
        ScanProvider,
        _fit_image_for_anthropic,
        allowed_models,
        anthropic_error,
        enabled_providers,
        extract_anthropic_text,
        extract_openai_text,
        get_provider,
        image_part,
        openai_base_url,
        openai_chat_completions_url,
        openai_requires_key,
        openai_retry_after_seconds,
        normalize_scanner_request_timeout,
        post_anthropic_messages,
        post_openai_chat,
        provider_key_help_url,
        provider_label,
        require_scanner_capability_mode,
        resolve_provider_name,
        resolve_scanner_request_timeout,
        text_part,
    )
    DEPS = True
except ModuleNotFoundError:
    HTTPException = Exception
    DEPS = False


LOCAL_URL = "http://127.0.0.1:11434/v1"


async def _noop_async(*_args, **_kwargs):
    return None


class _FakeResponse:
    def __init__(self, status_code=200, payload=None, headers=None):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.headers = headers or {}

    @property
    def is_error(self):
        return self.status_code >= 400

    def json(self):
        return self._payload


def _noisy_png_b64(edge: int) -> str:
    """A square PNG of random pixels, which compresses to roughly its raw size."""
    image = Image.frombytes("RGB", (edge, edge), os.urandom(edge * edge * 3))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode()


class _FakeClient:
    """Records what was sent so request shaping can be asserted."""

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    async def post(self, url, headers=None, json=None):
        self.calls.append({"url": url, "headers": headers or {}, "json": json or {}})
        result = self._responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


class _Fixture:
    """Shared setup only, deliberately not a TestCase."""

    def setUp(self):
        env = patch.dict(os.environ, {
            "OPENAI_SCANNER_ENABLED": "true",
            "OPENAI_ALLOWED_MODELS": "chosen-model,moondream",
            "GEMINI_ALLOWED_MODELS": "chosen-model",
        })
        env.start()
        self.addCleanup(env.stop)
        blocked = patch("services.provider_rate_limit.raise_if_provider_blocked")
        penalize = patch(
            "services.provider_rate_limit.penalize_provider_scope",
            side_effect=lambda *_args, seconds=None, **_kwargs: seconds or 30.0,
        )
        blocked.start()
        penalize.start()
        success = patch("services.provider_rate_limit.record_provider_scope_success")
        success.start()
        self.addCleanup(blocked.stop)
        self.addCleanup(penalize.stop)
        self.addCleanup(success.stop)
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.user = User(username="jason", hashed_password="x", role="admin", is_active=True)
        self.db.add(self.user)
        self.db.commit()

    def _set(self, key, value):
        self.db.add(UserSetting(user_id=self.user.id, key=key, value=value))
        self.db.commit()


@unittest.skipUnless(DEPS, "FastAPI/SQLAlchemy are not installed in this environment")
class ProviderResolutionTests(_Fixture, unittest.TestCase):

    def test_an_existing_install_with_no_setting_stays_on_gemini(self):
        # The upgrade path that matters: everyone already using this has a
        # gemini_api_key and no provider row at all.
        self._set("gemini_api_key", "AIzaSomethingSomething")
        self.assertEqual(resolve_provider_name(self.db, self.user.id), GEMINI)

    def test_choosing_openai_is_honoured(self):
        self._set("scanner_provider", "openai")
        self.assertEqual(resolve_provider_name(self.db, self.user.id), OPENAI)

    def test_a_disabled_selected_provider_fails_closed_for_scanning(self):
        self._set("scanner_provider", "openai")
        with patch.dict(os.environ, {"OPENAI_SCANNER_ENABLED": "false"}), \
                self.assertRaises(HTTPException) as caught:
            get_provider(self.db, self.user.id)

        self.assertEqual(caught.exception.status_code, 409)
        self.assertIn("no longer enabled", caught.exception.detail)
        # Settings can still render an available choice so the user can recover.
        with patch.dict(os.environ, {"OPENAI_SCANNER_ENABLED": "false"}):
            self.assertEqual(resolve_provider_name(self.db, self.user.id), GEMINI)

    def test_an_unknown_stored_value_falls_back_rather_than_failing_a_scan(self):
        self._set("scanner_provider", "definitely-not-a-provider")
        self.assertEqual(resolve_provider_name(self.db, self.user.id), GEMINI)

    def test_no_user_resolves_to_gemini(self):
        self.assertEqual(resolve_provider_name(self.db, None), GEMINI)

    def test_the_provider_reads_its_own_credential(self):
        self._set("openai_api_key", "sk-openai-value")
        self._set("scanner_provider", "openai")
        provider = get_provider(self.db, self.user.id)
        self.assertEqual(provider.name, OPENAI)
        self.assertEqual(provider.credential(self.db, self.user.id), "sk-openai-value")


@unittest.skipUnless(DEPS, "FastAPI/SQLAlchemy are not installed in this environment")
class AnthropicRegistrationTests(_Fixture, unittest.TestCase):

    def test_anthropic_is_off_by_default(self):
        with patch.dict(os.environ, {"ANTHROPIC_SCANNER_ENABLED": ""}):
            self.assertNotIn(ANTHROPIC, enabled_providers())

    def test_enabling_adds_anthropic_after_the_existing_providers(self):
        with patch.dict(os.environ, {"ANTHROPIC_SCANNER_ENABLED": "true"}):
            self.assertEqual(enabled_providers(), (GEMINI, OPENAI, ANTHROPIC))

    def test_installation_model_defaults_to_haiku_and_respects_the_allowlist(self):
        with patch.dict(os.environ, {
            "ANTHROPIC_MODEL": "",
            "ANTHROPIC_ALLOWED_MODELS": "claude-opus-5-5",
        }):
            self.assertEqual(
                allowed_models(ANTHROPIC), ["claude-haiku-5-5", "claude-opus-5-5"]
            )

    def test_choosing_anthropic_is_honoured(self):
        with patch.dict(os.environ, {"ANTHROPIC_SCANNER_ENABLED": "true"}):
            self._set("scanner_provider", "anthropic")
            self.assertEqual(resolve_provider_name(self.db, self.user.id), ANTHROPIC)

    def test_a_disabled_anthropic_selection_fails_closed_for_scanning(self):
        # A card photo must never be rerouted to Gemini because an administrator
        # switched Anthropic off after the user had chosen it.
        self._set("scanner_provider", "anthropic")
        with patch.dict(os.environ, {"ANTHROPIC_SCANNER_ENABLED": "false"}):
            with self.assertRaises(HTTPException) as caught:
                resolve_provider_name(self.db, self.user.id, require_enabled=True)
        self.assertEqual(caught.exception.status_code, 409)

    def test_anthropic_reads_its_own_credential_and_always_requires_one(self):
        self._set("anthropic_api_key", "  sk-ant-test  ")
        self._set("openai_api_key", "sk-openai")
        provider = ScanProvider(ANTHROPIC)
        self.assertEqual(provider.credential(self.db, self.user.id), "sk-ant-test")
        self.assertTrue(provider.requires_credential())
        self.assertIn("Anthropic", provider.missing_credential_message())

    def test_anthropic_needs_a_capability_proof_before_scanning(self):
        with self.assertRaises(HTTPException) as caught:
            require_scanner_capability_mode(
                self.db, self.user.id, ANTHROPIC, "claude-haiku-5-5"
            )
        self.assertEqual(caught.exception.status_code, 409)

    def test_label_and_key_help(self):
        self.assertEqual(provider_label(ANTHROPIC), "Anthropic Claude")
        self.assertEqual(provider_key_help_url(ANTHROPIC), ANTHROPIC_API_KEY_HELP_URL)

    def test_anthropic_does_not_enter_the_gemini_limiter(self):
        scope = ScanProvider(ANTHROPIC).rate_limit_scope("background")
        self.assertIsInstance(scope, type(nullcontext()))


@unittest.skipUnless(DEPS, "FastAPI/SQLAlchemy are not installed in this environment")
class RequestTimeoutResolutionTests(_Fixture, unittest.TestCase):

    def test_legacy_users_and_missing_users_get_the_safe_default(self):
        self.assertEqual(
            resolve_scanner_request_timeout(self.db, self.user.id, GEMINI),
            DEFAULT_SCANNER_REQUEST_TIMEOUT_SECONDS,
        )
        self.assertEqual(
            resolve_scanner_request_timeout(self.db, None, OPENAI),
            DEFAULT_SCANNER_REQUEST_TIMEOUT_SECONDS,
        )

    def test_supported_timeout_is_provider_specific(self):
        self._set(SCANNER_REQUEST_TIMEOUT_SETTINGS[OPENAI], "180")
        self.assertEqual(
            resolve_scanner_request_timeout(self.db, self.user.id, OPENAI), 180
        )
        self.assertEqual(
            resolve_scanner_request_timeout(self.db, self.user.id, GEMINI), 30
        )

    def test_corrupt_stored_timeout_falls_back_safely(self):
        for value in ("", "45", "180.0", "not-a-number"):
            with self.subTest(value=value):
                self.db.query(UserSetting).delete()
                self.db.commit()
                self._set(SCANNER_REQUEST_TIMEOUT_SETTINGS[GEMINI], value)
                self.assertEqual(
                    resolve_scanner_request_timeout(self.db, self.user.id, GEMINI),
                    DEFAULT_SCANNER_REQUEST_TIMEOUT_SECONDS,
                )

    def test_normalizer_accepts_only_the_exposed_choices(self):
        for value in (30, "60", 120, " 180 "):
            with self.subTest(value=value):
                self.assertEqual(normalize_scanner_request_timeout(value), int(value))
        for value in (None, True, 0, 29, 45, 181, "60.0"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_scanner_request_timeout(value)


@unittest.skipUnless(DEPS, "FastAPI/SQLAlchemy are not installed in this environment")
class ModelSelectionTests(_Fixture, unittest.TestCase):
    """Users pick their own model; the installation setting is the fallback.

    The two values are deliberately different and neither is a real default, so
    these fail if precedence breaks rather than passing by coincidence.
    """

    INSTALLATION = "installation-model"
    CHOSEN = "chosen-model"

    def test_no_choice_means_the_installation_model(self):
        self._set("scanner_provider", "openai")
        with patch.dict(os.environ, {"OPENAI_MODEL": self.INSTALLATION}):
            self.assertEqual(get_provider(self.db, self.user.id).model(), self.INSTALLATION)

    def test_a_users_own_model_wins(self):
        self._set("scanner_provider", "openai")
        self._set("scanner_model_openai", self.CHOSEN)
        with patch.dict(os.environ, {"OPENAI_MODEL": self.INSTALLATION}):
            self.assertEqual(get_provider(self.db, self.user.id).model(), self.CHOSEN)

    def test_whitespace_is_not_a_model(self):
        self._set("scanner_provider", "openai")
        self._set("scanner_model_openai", "   ")
        with patch.dict(os.environ, {"OPENAI_MODEL": self.INSTALLATION}):
            self.assertEqual(get_provider(self.db, self.user.id).model(), self.INSTALLATION)

    def test_the_installation_model_is_reported_separately(self):
        self._set("scanner_provider", "openai")
        self._set("scanner_model_openai", self.CHOSEN)
        with patch.dict(os.environ, {"OPENAI_MODEL": self.INSTALLATION}):
            provider = get_provider(self.db, self.user.id)
            self.assertEqual(provider.model(), self.CHOSEN)
            self.assertEqual(provider.installation_model(), self.INSTALLATION)

    def test_only_an_admins_verified_custom_model_reaches_runtime(self):
        self._set("scanner_provider", "openai")
        self._set("scanner_model_openai", "custom-vision-model")
        self._set(
            SCANNER_CUSTOM_MODEL_SETTINGS[OPENAI], "custom-vision-model"
        )
        with patch.dict(os.environ, {"OPENAI_MODEL": self.INSTALLATION}):
            self.assertEqual(
                get_provider(self.db, self.user.id).model(), "custom-vision-model"
            )

            self.user.role = "trainer"
            self.db.commit()
            self.assertEqual(
                get_provider(self.db, self.user.id).model(), self.INSTALLATION
            )

    def test_the_chosen_model_reaches_the_openai_request(self):
        self._set("scanner_provider", "openai")
        self._set("scanner_model_openai", self.CHOSEN)
        provider = get_provider(self.db, self.user.id)
        client = _FakeClient([_FakeResponse(200, {"choices": [{"message": {"content": "ok"}}]})])
        with patch.dict(os.environ, {"OPENAI_BASE_URL": LOCAL_URL, "OPENAI_MODEL": self.INSTALLATION}):
            asyncio.run(provider.generate_text(client, "", [text_part("hi")]))
        self.assertEqual(client.calls[0]["json"]["model"], self.CHOSEN)

    def test_the_chosen_model_reaches_the_gemini_request(self):
        # Gemini puts the model in the URL, so asserting provider.model() alone
        # would not have caught the request running on the installation model
        # while diagnostics recorded the user's choice.
        self._set("scanner_model_gemini", self.CHOSEN)
        captured = {}

        async def fake_post(client, url, api_key, payload, *, max_attempts=3):
            captured["url"] = url
            return _FakeResponse(200, {
                "candidates": [{"content": {"parts": [{"text": "ok"}]}}],
            })

        provider = get_provider(self.db, self.user.id)
        with patch("api.recognize.post_gemini_generate", new=fake_post):
            with patch.dict(os.environ, {"GEMINI_MODEL": self.INSTALLATION}):
                asyncio.run(provider.generate_text(_FakeClient([]), "k", [text_part("hi")]))
        self.assertIn(self.CHOSEN, captured["url"])
        self.assertNotIn(self.INSTALLATION, captured["url"])


@unittest.skipUnless(DEPS, "FastAPI/SQLAlchemy are not installed in this environment")
class EndpointConfigurationTests(unittest.TestCase):
    """The base URL is the administrator's, never the user's."""

    def test_it_defaults_to_the_hosted_api(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("OPENAI_BASE_URL", None)
            self.assertEqual(openai_base_url(), DEFAULT_OPENAI_BASE_URL)

    def test_a_configured_endpoint_is_used(self):
        with patch.dict(os.environ, {"OPENAI_BASE_URL": LOCAL_URL}):
            self.assertEqual(openai_base_url(), LOCAL_URL)

    def test_a_trailing_slash_does_not_produce_a_double_slash(self):
        with patch.dict(os.environ, {"OPENAI_BASE_URL": LOCAL_URL + "/"}):
            self.assertEqual(openai_chat_completions_url(), f"{LOCAL_URL}/chat/completions")

    def test_whitespace_is_not_a_configured_endpoint(self):
        # A value of spaces is truthy, so stripping has to happen before the
        # fallback or the base URL silently becomes empty.
        with patch.dict(os.environ, {"OPENAI_BASE_URL": "   "}):
            self.assertEqual(openai_base_url(), DEFAULT_OPENAI_BASE_URL)

    def test_the_hosted_api_needs_a_key_and_a_local_endpoint_does_not(self):
        with patch.dict(os.environ, {"OPENAI_BASE_URL": DEFAULT_OPENAI_BASE_URL}):
            self.assertTrue(openai_requires_key())
        with patch.dict(os.environ, {"OPENAI_BASE_URL": LOCAL_URL}):
            self.assertFalse(openai_requires_key())

    def test_an_invalid_key_requirement_does_not_disable_hosted_auth(self):
        with patch.dict(os.environ, {
            "OPENAI_BASE_URL": DEFAULT_OPENAI_BASE_URL,
            "OPENAI_API_KEY_REQUIRED": "typo",
        }):
            self.assertTrue(openai_requires_key())

    def test_the_administrator_can_give_a_custom_endpoint_a_friendly_label(self):
        with patch.dict(os.environ, {
            "OPENAI_BASE_URL": LOCAL_URL,
            "OPENAI_PROVIDER_LABEL": "  Local   Ollama  ",
        }):
            self.assertEqual(provider_label(OPENAI), "Local Ollama")

    def test_an_invalid_provider_label_uses_a_safe_default(self):
        with patch.dict(os.environ, {
            "OPENAI_BASE_URL": LOCAL_URL,
            "OPENAI_PROVIDER_LABEL": "x" * 61,
        }):
            self.assertEqual(provider_label(OPENAI), "OpenAI-compatible")


@unittest.skipUnless(DEPS, "FastAPI/SQLAlchemy are not installed in this environment")
class RequestShapingTests(unittest.TestCase):

    def _run(self, provider, api_key, parts, responses):
        client = _FakeClient(responses)
        with patch("services.provider_rate_limit.raise_if_provider_blocked"), patch(
            "services.provider_rate_limit.record_provider_scope_success"
        ) as success:
            text, usage = asyncio.run(
                provider.generate_text(client, api_key, parts)
            )
        return client, text, usage, success

    def test_openai_sends_text_and_an_image_data_uri(self):
        payload = {"choices": [{"message": {"content": '{"name": "Quaxly"}'}}],
                   "usage": {"total_tokens": 12}}
        with patch.dict(os.environ, {"OPENAI_BASE_URL": LOCAL_URL, "OPENAI_MODEL": "moondream"}):
            client, text, usage, success = self._run(
                ScanProvider(OPENAI), "",
                [text_part("Describe"), image_part("image/jpeg", "QUJD")],
                [_FakeResponse(200, payload)],
            )
        sent = client.calls[0]["json"]
        self.assertEqual(sent["model"], "moondream")
        content = sent["messages"][0]["content"]
        self.assertEqual(content[0], {"type": "text", "text": "Describe"})
        self.assertEqual(content[1]["type"], "image_url")
        self.assertEqual(content[1]["image_url"]["url"], "data:image/jpeg;base64,QUJD")
        self.assertEqual(text, '{"name": "Quaxly"}')
        self.assertEqual(extract_openai_text(payload), '{"name": "Quaxly"}')
        self.assertEqual(usage, {"total_tokens": 12})
        success.assert_called_once()

    def test_no_authorization_header_when_there_is_no_key(self):
        # A local server has nothing to authenticate, and an empty bearer token
        # is worse than no header at all.
        with patch.dict(os.environ, {"OPENAI_BASE_URL": LOCAL_URL}):
            client, _, _, _ = self._run(
                ScanProvider(OPENAI), "",
                [text_part("hi")],
                [_FakeResponse(200, {"choices": [{"message": {"content": "ok"}}]})],
            )
        self.assertNotIn("Authorization", client.calls[0]["headers"])

    def test_the_key_is_sent_when_there_is_one(self):
        with patch.dict(os.environ, {"OPENAI_BASE_URL": DEFAULT_OPENAI_BASE_URL}):
            client, _, _, _ = self._run(
                ScanProvider(OPENAI), "sk-abc",
                [text_part("hi")],
                [_FakeResponse(200, {"choices": [{"message": {"content": "ok"}}]})],
            )
        self.assertEqual(client.calls[0]["headers"]["Authorization"], "Bearer sk-abc")

    def test_gemini_still_sends_its_own_wire_format(self):
        captured = {}

        async def fake_post(client, url, api_key, payload, *, max_attempts=3):
            captured["payload"] = payload
            return _FakeResponse(200, {
                "candidates": [{"content": {"parts": [{"text": "  hello  "}]}}],
                "usageMetadata": {"totalTokenCount": 3},
            })

        with patch("api.recognize.post_gemini_generate", new=fake_post):
            client, text, usage, success = self._run(
                ScanProvider(GEMINI), "AIzaKey",
                [text_part("Describe"), image_part("image/png", "QUJD")],
                [],
            )
        parts = captured["payload"]["contents"][0]["parts"]
        self.assertEqual(parts[0], {"text": "Describe"})
        self.assertEqual(parts[1]["inline_data"]["mime_type"], "image/png")
        self.assertEqual(parts[1]["inline_data"]["data"], "QUJD")
        # Passthrough: visual verification records this text unstripped upstream,
        # so the adapter must not quietly trim it.
        self.assertEqual(text, "  hello  ")
        self.assertEqual(usage, {"totalTokenCount": 3})
        success.assert_not_called()


@unittest.skipUnless(DEPS, "FastAPI/SQLAlchemy are not installed in this environment")
class ErrorMappingTests(unittest.TestCase):

    def _call(self, responses, api_key="sk-x"):
        client = _FakeClient(responses)
        self._last_client = client
        with patch("services.provider_rate_limit.raise_if_provider_blocked"), patch(
            "services.provider_rate_limit.penalize_provider_scope",
            side_effect=lambda *_args, seconds=None, **_kwargs: seconds or 30.0,
        ), patch("services.provider_rate_limit.record_provider_scope_success"):
            return asyncio.run(
                post_openai_chat(client, "http://x/chat/completions", api_key, {}, max_attempts=2)
            )

    def test_a_rate_limit_surfaces_as_429_with_retry_after(self):
        with self.assertRaises(HTTPException) as caught:
            self._call([_FakeResponse(429, {"error": {"message": "slow down"}},
                                      {"retry-after": "7"})])
        self.assertEqual(caught.exception.status_code, 429)
        self.assertEqual(caught.exception.headers["Retry-After"], "7")
        self.assertEqual(caught.exception.retry_after_seconds, 7.0)
        # The provider's own wording stays out of the detail.
        self.assertNotIn("slow down", str(caught.exception.detail))

    def test_a_rejected_key_is_a_400_not_a_500(self):
        with patch.dict(os.environ, {"OPENAI_BASE_URL": DEFAULT_OPENAI_BASE_URL}):
            with self.assertRaises(HTTPException) as caught:
                self._call([_FakeResponse(401, {"error": {"message": "bad key"}})])
        self.assertEqual(caught.exception.status_code, 400)
        self.assertEqual(caught.exception.rejection_reason, "authentication")

    def test_only_a_known_multiple_image_rejection_is_classified_for_fallback(self):
        with self.assertRaises(HTTPException) as caught:
            self._call([_FakeResponse(400, {"error": {
                "message": "This model supports only one image per request."
            }})])
        self.assertEqual(
            caught.exception.rejection_reason,
            "multiple_images_unsupported",
        )

        with self.assertRaises(HTTPException) as generic:
            self._call([_FakeResponse(409, {"error": {
                "message": "Request conflict."
            }})])
        self.assertEqual(generic.exception.rejection_reason, "request_rejected")

    def test_an_auth_error_never_echoes_the_upstream_text(self):
        # This is the class where endpoints quote the offending credential back,
        # and the detail is persisted as a queue error and logged.
        with patch.dict(os.environ, {"OPENAI_BASE_URL": DEFAULT_OPENAI_BASE_URL}):
            with self.assertRaises(HTTPException) as caught:
                self._call([_FakeResponse(401, {"error": {
                    "message": "Invalid API key: my-company-secret-value"}})])
        self.assertNotIn("my-company-secret-value", str(caught.exception.detail))

    def test_a_rate_limit_carries_the_metadata_the_queue_reads(self):
        # scan_queue pulls these by getattr; without them a rate-limited item is
        # rescheduled with no backoff at all.
        with self.assertRaises(HTTPException) as caught:
            self._call([_FakeResponse(429, {}, {"retry-after": "12"})])
        self.assertEqual(getattr(caught.exception, "retry_after_seconds", None), 12.0)
        self.assertEqual(getattr(caught.exception, "retry_reason", None), "rate_limit")

    def test_exhausted_billing_quota_is_permanent(self):
        with self.assertRaises(HTTPException) as caught:
            self._call([_FakeResponse(429, {"error": {
                "type": "insufficient_quota", "code": "insufficient_quota"
            }})])
        self.assertEqual(caught.exception.status_code, 400)
        self.assertEqual(caught.exception.rejection_reason, "billing")
        self.assertFalse(hasattr(caught.exception, "retry_after_seconds"))

    def test_arbitrary_upstream_secret_is_never_logged(self):
        secret = "arbitrary-compatible-endpoint-secret"
        with patch("logging.Logger._log") as log_call:
            with self.assertRaises(HTTPException):
                self._call([_FakeResponse(400, {"error": {"message": secret}})])
        self.assertNotIn(secret, repr(log_call.call_args_list))

    def test_no_upstream_text_reaches_the_detail_on_any_status(self):
        # Pattern redaction can only catch shapes it knows. An arbitrary
        # credential is not a shape, so provider text is kept out of the detail
        # entirely: the detail is returned to callers, persisted as a queue
        # error and shown in job details.
        secret = "my-company-secret-value"
        for status in (429, 404, 500, 502):
            with self.subTest(status=status):
                body = {"error": {"message": f"Invalid API key: {secret}"}}
                # 502 is a transient class and is retried, so it needs a second
                # response to exhaust the attempts.
                responses = [_FakeResponse(status, body)] * 2
                with self.assertRaises(HTTPException) as caught:
                    self._call(responses)
                self.assertNotIn(secret, str(caught.exception.detail))

    def test_a_429_without_retry_after_uses_the_shared_initial_delay(self):
        with self.assertRaises(HTTPException) as caught:
            self._call([_FakeResponse(429, {})])
        self.assertEqual(caught.exception.retry_after_seconds, 30.0)

    def test_list_content_is_joined_rather_than_returned_raw(self):
        # Some OpenAI-compatible servers answer with content parts. Returned raw
        # it would pass here and fail later on .strip() as a 500.
        text = extract_openai_text({"choices": [{"message": {"content": [
            {"type": "text", "text": "{\"name\": "},
            {"type": "text", "text": "\"Quaxly\"}"},
        ]}}]})
        self.assertEqual(text, '{"name": "Quaxly"}')

    def test_an_unexpected_content_type_is_rejected(self):
        with self.assertRaises(ValueError):
            extract_openai_text({"choices": [{"message": {"content": 42}}]})

    def test_null_content_is_an_empty_string(self):
        self.assertEqual(
            extract_openai_text({"choices": [{"message": {"content": None}}]}), ""
        )

    def test_a_malformed_success_is_a_permanent_configuration_error(self):
        provider = ScanProvider(OPENAI)
        client = _FakeClient([_FakeResponse(200, {"unexpected": True})])
        with patch.dict(os.environ, {"OPENAI_BASE_URL": LOCAL_URL}), patch(
            "services.provider_rate_limit.raise_if_provider_blocked"
        ):
            with self.assertRaises(HTTPException) as caught:
                asyncio.run(provider.generate_text(client, "", [text_part("hi")]))
        self.assertEqual(caught.exception.status_code, 400)
        self.assertIn("incompatible response", caught.exception.detail)

    def test_a_rejected_gemini_model_also_points_at_settings(self):
        # A user who named their own Gemini model must not be sent after
        # GEMINI_MODEL, which only an administrator can change.

        from api.recognize import post_gemini_generate

        class _Resp:
            status_code = 404
            headers = {}
            is_error = True

            def json(self):
                return {"error": {"message": "model not found"}}

        class _Client:
            async def post(self, url, headers=None, json=None):
                return _Resp()

        with patch("api.recognize.acquire_gemini_slot", new=_noop_async):
            with self.assertRaises(HTTPException) as caught:
                asyncio.run(post_gemini_generate(
                    _Client(),
                    "https://x/v1beta/models/my-own-model:generateContent",
                    "k", {}, max_attempts=1,
                ))
        self.assertEqual(caught.exception.status_code, 400)
        self.assertIn("my-own-model", caught.exception.detail)
        self.assertIn("Einstellungen", caught.exception.detail)

    def test_a_missing_model_names_the_model_and_points_at_settings(self):
        # A user who set their own model must be told which one failed and where
        # to change it, not sent after an env var they cannot see.
        client = _FakeClient([_FakeResponse(404, {"error": {"message": "no such model"}})])
        with patch("services.provider_rate_limit.raise_if_provider_blocked"), self.assertRaises(HTTPException) as caught:
            asyncio.run(post_openai_chat(
                client, "http://x/chat/completions", "", {"model": "made-up-model"},
                max_attempts=1,
            ))
        self.assertEqual(caught.exception.status_code, 400)
        self.assertIn("made-up-model", caught.exception.detail)
        self.assertIn("Settings", caught.exception.detail)

    def test_a_transient_error_is_retried_and_can_succeed(self):
        good = _FakeResponse(200, {"choices": [{"message": {"content": "ok"}}]})

        async def _no_backoff(*_args, **_kwargs):
            return None

        # Patched to a real coroutine, not a lambda delegating back to the
        # patched name, which would recurse.
        with patch("asyncio.sleep", new=_no_backoff):
            resp = self._call([_FakeResponse(503), good])
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(self._last_client.calls), 2)

    def test_an_unparseable_response_is_reported_not_swallowed(self):
        with self.assertRaises(ValueError):
            extract_openai_text({"unexpected": True})


@unittest.skipUnless(DEPS, "FastAPI/SQLAlchemy are not installed in this environment")
class AnthropicRequestShapingTests(unittest.TestCase):

    def _run(self, provider, api_key, parts, responses):
        client = _FakeClient(responses)
        with patch("services.provider_rate_limit.raise_if_provider_blocked"), patch(
            "services.provider_rate_limit.record_provider_scope_success"
        ) as success:
            text, usage = asyncio.run(
                provider.generate_text(client, api_key, parts)
            )
        return client, text, usage, success

    def test_anthropic_sends_native_blocks_headers_and_model(self):
        payload = {"content": [{"type": "text", "text": '{"name": "Squirtle"}'}],
                   "usage": {"input_tokens": 1200, "output_tokens": 30}}
        with patch.dict(os.environ, {"ANTHROPIC_MODEL": "claude-opus-5-5"}):
            client, text, usage, success = self._run(
                ScanProvider(ANTHROPIC), "sk-ant-x",
                [text_part("Describe"), image_part("image/jpeg", "QUJD")],
                [_FakeResponse(200, payload)],
            )
        call = client.calls[0]
        self.assertEqual(call["url"], ANTHROPIC_MESSAGES_URL)
        self.assertEqual(call["headers"]["x-api-key"], "sk-ant-x")
        self.assertEqual(call["headers"]["anthropic-version"], "2023-06-01")
        self.assertNotIn("Authorization", call["headers"])
        sent = call["json"]
        self.assertEqual(sent["model"], "claude-opus-5-5")
        self.assertEqual(sent["max_tokens"], 16000)
        self.assertEqual(sent["messages"][0]["role"], "user")
        content = sent["messages"][0]["content"]
        self.assertEqual(content[0], {"type": "text", "text": "Describe"})
        self.assertEqual(content[1], {"type": "image", "source": {
            "type": "base64", "media_type": "image/jpeg", "data": "QUJD"}})
        self.assertEqual(text, '{"name": "Squirtle"}')
        self.assertEqual(usage, {"input_tokens": 1200, "output_tokens": 30})
        success.assert_called_once()

    def test_the_users_chosen_model_reaches_the_request(self):
        client, _, _, _ = self._run(
            ScanProvider(ANTHROPIC, "claude-sonnet-5-5"), "sk-ant-x",
            [text_part("hi")],
            [_FakeResponse(200, {"content": [{"type": "text", "text": "ok"}]})],
        )
        self.assertEqual(client.calls[0]["json"]["model"], "claude-sonnet-5-5")

    def test_multiple_text_blocks_are_joined_and_other_blocks_ignored(self):
        payload = {"content": [
            {"type": "text", "text": "a"},
            {"type": "thinking", "thinking": "x"},
            {"type": "text", "text": "b"},
        ]}
        self.assertEqual(extract_anthropic_text(payload), "ab")

    def test_a_response_without_text_is_an_empty_string(self):
        self.assertEqual(
            extract_anthropic_text({"content": [], "stop_reason": "refusal"}), ""
        )
        self.assertEqual(extract_anthropic_text({"stop_reason": "refusal"}), "")

    def test_a_refusal_is_an_empty_answer_not_a_server_error(self):
        _, text, _, _ = self._run(
            ScanProvider(ANTHROPIC), "sk-ant-x",
            [text_part("hi")],
            [_FakeResponse(200, {"content": [], "stop_reason": "refusal"})],
        )
        self.assertEqual(text, "")

    def test_content_that_is_not_a_list_is_rejected(self):
        with self.assertRaises(ValueError):
            extract_anthropic_text({"content": "plain string"})

    def test_a_malformed_success_is_a_permanent_configuration_error(self):
        for body in ({"content": 42}, ["not", "an", "object"]):
            with self.subTest(body=body), self.assertRaises(HTTPException) as caught:
                self._run(
                    ScanProvider(ANTHROPIC), "sk-ant-x",
                    [text_part("hi")],
                    [_FakeResponse(200, body)],
                )
            self.assertEqual(caught.exception.status_code, 400)
            self.assertIn("incompatible response", caught.exception.detail)

    def test_an_oversized_image_is_downscaled_to_jpeg(self):
        # A reference image may be up to 5 MB, more than the Messages API takes.
        oversized = _noisy_png_b64(1300)
        self.assertGreater(len(base64.b64decode(oversized)), ANTHROPIC_MAX_IMAGE_BYTES)
        mime, data = _fit_image_for_anthropic("image/png", oversized)
        self.assertEqual(mime, "image/jpeg")
        raw = base64.b64decode(data)
        self.assertLessEqual(len(raw), ANTHROPIC_MAX_IMAGE_BYTES)
        with Image.open(io.BytesIO(raw)) as img:
            self.assertEqual(img.format, "JPEG")
            self.assertLessEqual(max(img.size), 1568)

    def test_an_oversized_wide_image_keeps_its_aspect_ratio(self):
        image = Image.frombytes("RGB", (3000, 500), os.urandom(3000 * 500 * 3))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        _, data = _fit_image_for_anthropic(
            "image/png", base64.b64encode(buffer.getvalue()).decode()
        )
        with Image.open(io.BytesIO(base64.b64decode(data))) as img:
            self.assertEqual(img.size, (1568, 261))

    def test_a_normal_image_is_passed_through_untouched(self):
        self.assertEqual(
            _fit_image_for_anthropic("image/jpeg", "QUJD"), ("image/jpeg", "QUJD")
        )

    def test_oversized_data_that_is_not_an_image_is_passed_through(self):
        # The provider's own rejection is then mapped like any other, instead
        # of an image-decoding failure surfacing here as a 500.
        junk = base64.b64encode(b"x" * (ANTHROPIC_MAX_IMAGE_BYTES + 1)).decode()
        self.assertEqual(
            _fit_image_for_anthropic("image/png", junk), ("image/png", junk)
        )

    def test_an_oversized_image_is_downscaled_inside_the_request(self):
        client, _, _, _ = self._run(
            ScanProvider(ANTHROPIC), "sk-ant-x",
            [text_part("Compare"), image_part("image/png", _noisy_png_b64(1300))],
            [_FakeResponse(200, {"content": [{"type": "text", "text": "1"}]})],
        )
        source = client.calls[0]["json"]["messages"][0]["content"][1]["source"]
        self.assertEqual(source["media_type"], "image/jpeg")
        self.assertLessEqual(
            len(base64.b64decode(source["data"])), ANTHROPIC_MAX_IMAGE_BYTES
        )


@unittest.skipUnless(DEPS, "FastAPI/SQLAlchemy are not installed in this environment")
class AnthropicErrorMappingTests(unittest.TestCase):

    SECRET = "upstream secret text"

    def _call(self, responses, payload=None):
        client = _FakeClient(responses)
        self._last_client = client

        async def _no_backoff(*_args, **_kwargs):
            return None

        with patch("services.provider_rate_limit.raise_if_provider_blocked"), patch(
            "services.provider_rate_limit.penalize_provider_scope",
            side_effect=lambda *_args, seconds=None, **_kwargs: seconds or 30.0,
        ) as penalize, patch(
            "services.provider_rate_limit.record_provider_scope_success"
        ), patch("asyncio.sleep", new=_no_backoff):
            self._penalize = penalize
            return asyncio.run(
                post_anthropic_messages(client, "sk-ant-x", payload or {}, max_attempts=2)
            )

    def _err(self, status, etype, message=None, code=None, headers=None):
        body = {"type": "error", "error": {"type": etype, "message": message or self.SECRET}}
        if code:
            body["error"]["details"] = {"error_code": code}
        return _FakeResponse(status, body, headers)

    def _rejection(self, responses, payload=None):
        with self.assertRaises(HTTPException) as caught:
            self._call(responses, payload)
        return caught.exception

    def test_rate_limit_is_429_with_retry_after(self):
        error = self._rejection(
            [self._err(429, "rate_limit_error", headers={"retry-after": "7"})]
        )
        self.assertEqual(error.status_code, 429)
        self.assertEqual(error.retry_after_seconds, 7.0)
        self.assertEqual(error.retry_reason, "rate_limit")
        self.assertEqual(error.headers["Retry-After"], "7")
        self._penalize.assert_called_once()
        self.assertEqual(self._penalize.call_args.args[1], ANTHROPIC)

    def test_spend_limit_is_permanent_billing(self):
        # A key with a spend limit answers 429. Treated as a rate limit, the
        # queue would keep retrying a request that can never succeed.
        error = self._rejection([
            self._err(429, "rate_limit_error", code="enforced_spend_limit_reached",
                      headers={"retry-after": "7"}),
            _FakeResponse(200, {"content": []}),
        ])
        self.assertEqual(error.status_code, 400)
        self.assertEqual(error.rejection_reason, "billing")
        self.assertFalse(hasattr(error, "retry_after_seconds"))
        self.assertEqual(len(self._last_client.calls), 1)
        self._penalize.assert_not_called()

    def test_billing_error_is_permanent(self):
        error = self._rejection([self._err(402, "billing_error")])
        self.assertEqual(error.status_code, 400)
        self.assertEqual(error.rejection_reason, "billing")

    def test_low_credit_balance_is_permanent(self):
        error = self._rejection([self._err(
            400, "invalid_request_error",
            message="Your credit balance is too low to access the Anthropic API.",
        )])
        self.assertEqual(error.rejection_reason, "billing")
        self.assertNotIn("credit balance", str(error.detail))
        self.assertEqual(len(self._last_client.calls), 1)

    def test_user_configured_spend_limits_are_permanent_billing(self):
        # Anthropic documents HTTP 400 for organization/workspace limits set
        # by the account owner, distinct from the tier cap's coded HTTP 429.
        for prefix in (
            "You have reached your specified API usage limits",
            "You have reached your specified workspace API usage limits",
        ):
            with self.subTest(prefix=prefix):
                error = self._rejection([self._err(
                    400, "invalid_request_error",
                    message=f"{prefix}. Access resumes next month. {self.SECRET}",
                )])
                self.assertEqual(error.rejection_reason, "billing")
                self.assertIn("billing quota", error.detail)
                self.assertNotIn(self.SECRET, error.detail)
                self.assertEqual(len(self._last_client.calls), 1)
                self._penalize.assert_not_called()

    def test_explicit_no_retry_stops_a_transient_error(self):
        error = self._rejection([
            self._err(500, "api_error", headers={"x-should-retry": "false"}),
            _FakeResponse(200, {"content": []}),
        ])
        self.assertEqual(error.rejection_reason, "provider_no_retry")
        from services.scan_queue import PermanentScanError, _scan_error_from_http
        self.assertIsInstance(_scan_error_from_http(error), PermanentScanError)
        self.assertEqual(len(self._last_client.calls), 1)
        self.assertNotIn(self.SECRET, error.detail)
        self._penalize.assert_not_called()

    def test_other_bad_request_is_invalid_request(self):
        for status in (400, 409, 422):
            with self.subTest(status=status):
                error = self._rejection([self._err(status, "invalid_request_error")])
                self.assertEqual(error.status_code, 400)
                self.assertEqual(error.rejection_reason, "invalid_request")
                self.assertNotIn("key", str(error.detail).lower())

    def test_rejected_key_is_authentication(self):
        for status, etype in ((401, "authentication_error"), (403, "permission_error")):
            with self.subTest(status=status):
                error = self._rejection([self._err(status, etype)])
                self.assertEqual(error.status_code, 400)
                self.assertEqual(error.rejection_reason, "authentication")
                self.assertIn("key", str(error.detail).lower())

    def test_unknown_model_names_the_model(self):
        error = self._rejection(
            [self._err(404, "not_found_error")], {"model": "claude-x"}
        )
        self.assertEqual(error.status_code, 400)
        self.assertEqual(error.rejection_reason, "model_not_found")
        self.assertIn("claude-x", error.detail)
        self.assertIn("Settings", error.detail)

    def test_too_large_is_permanent(self):
        error = self._rejection([self._err(413, "request_too_large")])
        self.assertEqual(error.status_code, 400)
        self.assertEqual(error.rejection_reason, "request_too_large")

    def test_overloaded_is_retried_then_succeeds(self):
        resp = self._call([
            self._err(529, "overloaded_error"),
            _FakeResponse(200, {"content": [{"type": "text", "text": "ok"}]}),
        ])
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(self._last_client.calls), 2)

    def test_overloaded_twice_becomes_transient_503(self):
        # 503 is what the queue reschedules, so a batch survives an overload.
        error = self._rejection([self._err(529, "overloaded_error")] * 2)
        self.assertEqual(error.status_code, 503)
        self.assertEqual(len(self._last_client.calls), 2)

    def test_server_errors_are_retried_then_503(self):
        for status in (500, 504):
            with self.subTest(status=status):
                error = self._rejection([self._err(status, "api_error")] * 2)
                self.assertEqual(error.status_code, 503)
                self.assertEqual(len(self._last_client.calls), 2)

    def test_network_error_is_retried_then_503(self):
        error = self._rejection(
            [httpx.ConnectError("refused"), httpx.ConnectError("refused")]
        )
        self.assertEqual(error.status_code, 503)
        self.assertEqual(len(self._last_client.calls), 2)

    def test_network_error_is_retried_and_can_succeed(self):
        resp = self._call([
            httpx.ConnectError("refused"),
            _FakeResponse(200, {"content": []}),
        ])
        self.assertEqual(resp.status_code, 200)

    def test_an_unlisted_status_is_still_classified(self):
        self.assertEqual(self._rejection([_FakeResponse(418)]).status_code, 400)
        self.assertEqual(self._rejection([_FakeResponse(502)]).status_code, 503)

    def test_upstream_text_never_reaches_detail(self):
        cases = [
            (400, "invalid_request_error"), (401, "authentication_error"),
            (402, "billing_error"), (403, "permission_error"),
            (404, "not_found_error"), (413, "request_too_large"),
            (429, "rate_limit_error"), (500, "api_error"), (529, "overloaded_error"),
        ]
        for status, etype in cases:
            with self.subTest(status=status):
                error = self._rejection([self._err(status, etype)] * 2)
                self.assertNotIn(self.SECRET, str(error.detail))

    def test_upstream_text_and_the_key_are_never_logged(self):
        with patch("logging.Logger._log") as log_call:
            for status in (400, 401, 429, 529):
                with self.assertRaises(HTTPException):
                    self._call([self._err(status, "api_error")] * 2)
        logged = repr(log_call.call_args_list)
        self.assertNotIn(self.SECRET, logged)
        self.assertNotIn("sk-ant-x", logged)

    def test_error_body_that_is_not_json_is_tolerated(self):
        class _NotJson(_FakeResponse):
            def json(self):
                raise ValueError("no json")

        self.assertEqual(anthropic_error(_NotJson(500)), ("", "", ""))
        self.assertEqual(anthropic_error(_FakeResponse(400, ["list"])), ("", "", ""))
        self.assertEqual(
            anthropic_error(self._err(429, "rate_limit_error", code="enforced_spend_limit_reached")),
            ("rate_limit_error", "enforced_spend_limit_reached", self.SECRET),
        )
        self.assertEqual(self._rejection([_NotJson(400)]).rejection_reason, "invalid_request")

    def test_a_blocked_scope_is_a_rate_limit_without_a_request(self):
        from services.provider_rate_limit import ProviderScopeBlockedError

        client = _FakeClient([])
        with patch(
            "services.provider_rate_limit.raise_if_provider_blocked",
            side_effect=ProviderScopeBlockedError(12.0, "rate_limit"),
        ), self.assertRaises(HTTPException) as caught:
            asyncio.run(post_anthropic_messages(client, "sk-ant-x", {}))
        self.assertEqual(caught.exception.status_code, 429)
        self.assertEqual(caught.exception.retry_after_seconds, 12.0)
        self.assertEqual(client.calls, [])


@unittest.skipUnless(DEPS, "FastAPI/SQLAlchemy are not installed in this environment")
class RateLimiterIsolationTests(_Fixture, unittest.TestCase):
    """The Gemini limiter is keyed by the API key, so a keyless provider must
    never enter it: every such user would share one bucket and one penalty."""

    def test_gemini_uses_its_priority_scope(self):
        entered = []

        class _Scope:
            def __enter__(self): entered.append(True)
            def __exit__(self, *a): return False

        with patch("services.gemini_rate_limit.gemini_priority_scope", return_value=_Scope()):
            with ScanProvider(GEMINI).rate_limit_scope("background"):
                pass
        self.assertEqual(entered, [True])

    def test_openai_does_not_enter_the_gemini_limiter(self):
        called = []
        with patch("services.gemini_rate_limit.gemini_priority_scope",
                   side_effect=lambda *a, **k: called.append(a)):
            scope = ScanProvider(OPENAI).rate_limit_scope("background")
            with scope:
                pass
        self.assertEqual(called, [])
        self.assertIsInstance(scope, type(nullcontext()))


@unittest.skipUnless(DEPS, "FastAPI/SQLAlchemy are not installed in this environment")
class CredentialGateTests(_Fixture, unittest.TestCase):

    def test_a_local_endpoint_needs_no_credential(self):
        self._set("scanner_provider", "openai")
        with patch.dict(os.environ, {"OPENAI_BASE_URL": LOCAL_URL}):
            provider = get_provider(self.db, self.user.id)
            self.assertFalse(provider.requires_credential())

    def test_the_hosted_api_still_needs_one(self):
        self._set("scanner_provider", "openai")
        with patch.dict(os.environ, {"OPENAI_BASE_URL": DEFAULT_OPENAI_BASE_URL}):
            provider = get_provider(self.db, self.user.id)
            self.assertTrue(provider.requires_credential())
            self.assertEqual(provider.credential(self.db, self.user.id), "")

    def test_gemini_always_needs_one(self):
        self.assertTrue(ScanProvider(GEMINI).requires_credential())


@unittest.skipUnless(DEPS, "FastAPI/SQLAlchemy are not installed in this environment")
class PerUserResolutionTests(_Fixture, unittest.TestCase):
    """The background drain processes every user's jobs in one pass, so the
    provider has to be resolved per item owner. Resolving it once per drain would
    silently scan everyone with whoever happened to be first in the queue."""

    def setUp(self):
        super().setUp()
        self.other = User(username="mika", hashed_password="x", role="trainer", is_active=True)
        self.db.add(self.other)
        self.db.commit()
        self.db.add(UserSetting(user_id=self.other.id, key="scanner_provider", value="openai"))
        self.db.commit()

    def test_two_users_in_one_pass_get_their_own_provider(self):
        self.assertEqual(get_provider(self.db, self.user.id).name, GEMINI)
        self.assertEqual(get_provider(self.db, self.other.id).name, OPENAI)

    def test_resolution_is_not_cached_between_users(self):
        # Interleaved deliberately: a cached first answer would show up here.
        order = [self.user.id, self.other.id, self.user.id, self.other.id]
        names = [get_provider(self.db, uid).name for uid in order]
        self.assertEqual(names, [GEMINI, OPENAI, GEMINI, OPENAI])

@unittest.skipUnless(DEPS, "FastAPI/SQLAlchemy are not installed in this environment")
class RetryAfterBoundsTests(unittest.TestCase):
    """A hostile or broken endpoint must not be able to stall the queue."""

    def _retry_after(self, value):
        return openai_retry_after_seconds(_FakeResponse(429, {}, {"retry-after": value}))

    def test_an_infinite_value_is_rejected(self):
        # float("1e309") is inf; int() on it raises, which surfaced as a 500
        # while building the 429 response.
        self.assertIsNone(self._retry_after("1e309"))

    def test_an_enormous_finite_value_is_capped(self):
        # 1e308 is finite, so it passed through and then overflowed timedelta in
        # the queue, leaving the item leased and aborting the drain pass.
        capped = self._retry_after("1e308")
        self.assertIsNotNone(capped)
        self.assertLessEqual(capped, 14 * 24 * 60 * 60)

    def test_a_normal_value_is_untouched(self):
        self.assertEqual(self._retry_after("30"), 30.0)

    def test_http_date_uses_the_provider_date_as_baseline(self):
        response = _FakeResponse(429, {}, {
            "date": "Wed, 21 Oct 2015 07:28:00 GMT",
            "retry-after": "Wed, 21 Oct 2015 07:30:00 GMT",
        })
        self.assertEqual(openai_retry_after_seconds(response), 120.0)

    def test_openai_reset_duration_headers_are_supported(self):
        response = _FakeResponse(429, {}, {
            "x-ratelimit-reset-requests": "1m30s",
            "x-ratelimit-reset-tokens": "45s",
        })
        self.assertEqual(openai_retry_after_seconds(response), 90.0)

    def test_a_capped_value_still_builds_a_valid_429(self):
        client = _FakeClient([_FakeResponse(429, {}, {"retry-after": "1e308"})])
        with patch("services.provider_rate_limit.raise_if_provider_blocked"), patch(
            "services.provider_rate_limit.penalize_provider_scope",
            side_effect=lambda *_args, seconds=None, **_kwargs: seconds or 30.0,
        ), self.assertRaises(HTTPException) as caught:
            asyncio.run(post_openai_chat(client, "http://x/chat/completions", "", {}, max_attempts=1))
        self.assertEqual(caught.exception.status_code, 429)
        self.assertLessEqual(caught.exception.retry_after_seconds, 14 * 24 * 60 * 60)


@unittest.skipUnless(DEPS, "FastAPI/SQLAlchemy are not installed in this environment")
class RequestRejectionTests(unittest.TestCase):

    def test_a_400_is_not_reported_as_a_credential_problem(self):
        # A rejected image must not send a user with a valid key after their key.
        client = _FakeClient([_FakeResponse(400, {"error": {"message": "bad image"}})])
        with patch("services.provider_rate_limit.raise_if_provider_blocked"), self.assertRaises(HTTPException) as caught:
            asyncio.run(post_openai_chat(client, "http://x/chat/completions", "sk-x", {}, max_attempts=1))
        self.assertEqual(caught.exception.status_code, 400)
        self.assertNotIn("key", str(caught.exception.detail).lower())

    def test_a_401_still_points_at_the_key(self):
        with patch.dict(os.environ, {"OPENAI_BASE_URL": DEFAULT_OPENAI_BASE_URL}):
            client = _FakeClient([_FakeResponse(401, {})])
            with patch("services.provider_rate_limit.raise_if_provider_blocked"), self.assertRaises(HTTPException) as caught:
                asyncio.run(post_openai_chat(client, "http://x/chat/completions", "sk-x", {}, max_attempts=1))
        self.assertIn("key", str(caught.exception.detail).lower())


@unittest.skipUnless(DEPS, "FastAPI/SQLAlchemy are not installed in this environment")
class TraceRedactionTests(unittest.TestCase):
    """Upstream error text is echoed into the detail and recorded to disk, and
    some endpoints quote the offending key back at you."""

    def test_an_openai_key_is_redacted_from_a_recorded_error(self):
        from services.scan_trace import _redact_error

        message = "Incorrect API key provided: sk-proj-abcdefghijklmnopqrstuvwxyz012345"
        redacted = _redact_error(message)
        self.assertNotIn("sk-proj-abcdefghijklmnopqrstuvwxyz012345", redacted)
        self.assertIn("[REDACTED_API_KEY]", redacted)

    def test_a_gemini_key_is_still_redacted(self):
        from services.scan_trace import _redact_error

        redacted = _redact_error("key AIzaSyABCDEFGHIJKLMNOPQRSTUVWXYZ0123 failed")
        self.assertNotIn("AIzaSyABCDEFGHIJKLMNOPQRSTUVWXYZ0123", redacted)


if __name__ == "__main__":
    unittest.main()
