import asyncio
import base64
import io
import json
import os
import unittest
from unittest.mock import AsyncMock, patch

try:
    from fastapi import HTTPException
    from PIL import Image
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from api.settings import (
        ScannerConfigurationUpdate,
        SCANNER_TEST_IMAGE_B64,
        SCANNER_TEST_SECOND_IMAGE_B64,
        _get_user_settings,
        _safe_endpoint_summary,
        _scanner_configuration,
        test_scanner_configuration as run_scanner_configuration_test,
        update_scanner_configuration,
        get_setting,
        set_setting,
        update_settings,
    )
    from database import Base
    from models import User, UserSetting
    from services.scan_providers import (
        ProviderRequestRejectedError,
        SCANNER_REQUEST_TIMEOUT_OPTIONS,
        SCANNER_REQUEST_TIMEOUT_SETTINGS,
        SCANNER_CAPABILITY_DEGRADED,
        SCANNER_CAPABILITY_FULL,
        ScanProvider,
        gemini_fallback_enabled,
        get_provider,
        scanner_capability_mode,
    )
    DEPS = True
except ModuleNotFoundError:
    DEPS = False


@unittest.skipUnless(DEPS, "FastAPI/SQLAlchemy are not installed in this environment")
class ScannerConfigurationTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.user = User(username="admin", hashed_password="x", role="admin", is_active=True)
        self.db.add(self.user)
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def _rows(self):
        return {
            row.key: row.value
            for row in self.db.query(UserSetting).filter(UserSetting.user_id == self.user.id)
        }

    def test_default_installation_only_exposes_gemini(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("OPENAI_SCANNER_ENABLED", None)
            config = _scanner_configuration(self.db, self.user.id)
        self.assertEqual([item["id"] for item in config["providers"]], ["gemini"])
        self.assertEqual(config["status"], "api_key_required")
        self.assertEqual(config["visual_verification"], "automatic")
        self.assertEqual(config["providers"][0]["endpoint_type"], "hosted")
        self.assertNotIn("custom_model_allowed", config["providers"][0])
        self.assertNotIn("administrator", config)
        self.assertEqual(config["request_timeout_seconds"], 30)
        self.assertEqual(
            config["request_timeout_options"],
            list(SCANNER_REQUEST_TIMEOUT_OPTIONS),
        )
        self.assertEqual(config["providers"][0]["request_timeout_seconds"], 30)

    def test_disabled_stored_provider_requires_and_persists_fallback_retest(self):
        self.db.add_all([
            UserSetting(
                user_id=self.user.id,
                key="scanner_provider",
                value="openai",
            ),
            UserSetting(
                user_id=self.user.id,
                key="gemini_api_key",
                value="configured-gemini-key",
            ),
        ])
        self.db.commit()

        with patch.dict(os.environ, {"OPENAI_SCANNER_ENABLED": "false"}):
            before = _scanner_configuration(self.db, self.user.id)
        self.assertEqual(before["provider"], "gemini")
        self.assertEqual(before["status"], "retest_required")

        request = ScannerConfigurationUpdate(
            provider="gemini",
            model=before["model"],
            save_on_success=True,
        )
        with patch.dict(os.environ, {"OPENAI_SCANNER_ENABLED": "false"}), patch.object(
            ScanProvider,
            "generate_text",
            new=AsyncMock(return_value=("MAGENTA-GREEN", None)),
        ):
            result = asyncio.run(
                run_scanner_configuration_test(request, self.db, self.user)
            )
            after = _scanner_configuration(self.db, self.user.id)
            provider = get_provider(self.db, self.user.id)

        self.assertTrue(result["saved"])
        self.assertEqual(after["provider"], "gemini")
        self.assertEqual(after["status"], "ready")
        self.assertEqual(provider.name, "gemini")
        self.assertEqual(self._rows()["scanner_provider"], "gemini")

    def test_admin_gets_a_secret_free_server_summary(self):
        env = {
            "OPENAI_SCANNER_ENABLED": "true",
            "OPENAI_PROVIDER_LABEL": "  Local   Ollama  ",
            "OPENAI_BASE_URL": "https://user:password@vision.example.test:8443/v1?token=secret",
            "OPENAI_MODEL": "vision-default",
        }
        with patch.dict(os.environ, env):
            config = _scanner_configuration(self.db, self.user.id, is_admin=True)
        summary = config["administrator"]
        compatible = next(item for item in summary["providers"] if item["id"] == "openai")
        configured_openai = next(
            item for item in config["providers"] if item["id"] == "openai"
        )
        self.assertEqual(compatible["label"], "Local Ollama")
        self.assertEqual(compatible["endpoint"], "https://vision.example.test:8443")
        self.assertEqual(compatible["endpoint_type"], "custom")
        self.assertNotIn("password", repr(summary))
        self.assertNotIn("secret", repr(summary))
        self.assertTrue(configured_openai["custom_model_allowed"])
        self.assertEqual(configured_openai["custom_model"], "")

    def test_endpoint_summary_does_not_reflect_invalid_or_credential_data(self):
        self.assertEqual(_safe_endpoint_summary("not a URL"), "Configured endpoint")
        self.assertEqual(
            _safe_endpoint_summary("http://name:key@[2001:db8::1]:11434/v1?q=private#x"),
            "http://[2001:db8::1]:11434",
        )

    def test_enabled_provider_and_models_are_guided_by_admin_allowlist(self):
        env = {
            "OPENAI_SCANNER_ENABLED": "true",
            "OPENAI_MODEL": "vision-default",
            "OPENAI_ALLOWED_MODELS": "vision-fast,vision-accurate",
            "OPENAI_BASE_URL": "http://model-host:11434/v1",
        }
        with patch.dict(os.environ, env):
            config = _scanner_configuration(self.db, self.user.id)
        openai = next(item for item in config["providers"] if item["id"] == "openai")
        self.assertEqual(
            openai["models"], ["vision-default", "vision-fast", "vision-accurate"]
        )
        self.assertFalse(openai["requires_api_key"])
        self.assertEqual(openai["endpoint_type"], "custom")
        self.assertIsNone(openai["key_help_url"])

    def test_provider_model_and_key_are_tested_and_saved_atomically(self):
        env = {
            "OPENAI_SCANNER_ENABLED": "true",
            "OPENAI_MODEL": "vision-default",
            "OPENAI_ALLOWED_MODELS": "vision-fast",
            "OPENAI_BASE_URL": "https://api.openai.com/v1",
        }
        request = ScannerConfigurationUpdate(
            provider="openai",
            model="vision-fast",
            api_key="secret-value",
            save_on_success=True,
        )
        with patch.dict(os.environ, env), patch.object(
            ScanProvider,
            "generate_text",
            new=AsyncMock(return_value=("MAGENTA-GREEN", None)),
        ):
            result = asyncio.run(
                run_scanner_configuration_test(request, self.db, self.user)
            )
        rows = self._rows()
        self.assertEqual(rows["scanner_provider"], "openai")
        self.assertEqual(rows["scanner_model_openai"], "vision-fast")
        self.assertEqual(rows["scanner_custom_model_openai"], "")
        self.assertEqual(rows["openai_api_key"], "secret-value")
        self.assertNotIn("scanner_model_gemini", rows)
        self.assertNotIn("secret-value", repr(result))
        self.assertEqual(
            result,
            {"status": "ready", "saved": True, "visual_verification": True},
        )
        proof = json.loads(rows["scanner_capability_openai"])
        self.assertEqual(proof["model"], "vision-fast")
        self.assertEqual(proof["mode"], "full")
        self.assertNotIn("api.openai.com", rows["scanner_capability_openai"])

    def test_response_timeout_is_provider_specific_tested_and_saved_atomically(self):
        env = {
            "OPENAI_SCANNER_ENABLED": "true",
            "OPENAI_MODEL": "vision-default",
            "OPENAI_ALLOWED_MODELS": "vision-fast",
            "OPENAI_BASE_URL": "http://model-host:11434/v1",
        }
        request = ScannerConfigurationUpdate(
            provider="openai",
            model="vision-fast",
            request_timeout_seconds=180,
            save_on_success=True,
        )
        client_timeouts = []

        class CapturingClient:
            def __init__(self, *, timeout):
                client_timeouts.append(timeout)

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return False

        with patch.dict(os.environ, env), patch(
            "api.settings.httpx.AsyncClient", CapturingClient
        ), patch.object(
            ScanProvider,
            "generate_text",
            new=AsyncMock(return_value=("MAGENTA-GREEN", None)),
        ):
            result = asyncio.run(
                run_scanner_configuration_test(request, self.db, self.user)
            )
            config = _scanner_configuration(self.db, self.user.id)

        self.assertTrue(result["saved"])
        self.assertEqual(client_timeouts, [180])
        self.assertEqual(
            self._rows()[SCANNER_REQUEST_TIMEOUT_SETTINGS["openai"]], "180"
        )
        self.assertNotIn(SCANNER_REQUEST_TIMEOUT_SETTINGS["gemini"], self._rows())
        self.assertEqual(config["request_timeout_seconds"], 180)
        self.assertEqual(
            next(item for item in config["providers"] if item["id"] == "gemini")[
                "request_timeout_seconds"
            ],
            30,
        )

    def test_unsupported_response_timeout_is_rejected_without_writes(self):
        request = ScannerConfigurationUpdate(
            provider="gemini",
            model="gemini-flash-latest",
            api_key="test-key",
            request_timeout_seconds=45,
            save_on_success=True,
        )
        generate = AsyncMock()
        with patch.object(
            ScanProvider, "generate_text", new=generate
        ), self.assertRaises(HTTPException) as caught:
            asyncio.run(run_scanner_configuration_test(request, self.db, self.user))
        self.assertEqual(caught.exception.status_code, 422)
        self.assertEqual(self._rows(), {})
        generate.assert_not_awaited()

    def test_key_removal_preserves_timeout_and_cannot_change_it_without_test(self):
        self.db.add_all([
            UserSetting(user_id=self.user.id, key="scanner_provider", value="gemini"),
            UserSetting(
                user_id=self.user.id,
                key="scanner_model_gemini",
                value="gemini-flash-latest",
            ),
            UserSetting(
                user_id=self.user.id,
                key=SCANNER_REQUEST_TIMEOUT_SETTINGS["gemini"],
                value="120",
            ),
            UserSetting(user_id=self.user.id, key="gemini_api_key", value="secret"),
        ])
        self.db.commit()

        changed = ScannerConfigurationUpdate(
            provider="gemini",
            model="gemini-flash-latest",
            clear_api_key=True,
            request_timeout_seconds=180,
        )
        with self.assertRaises(HTTPException) as caught:
            update_scanner_configuration(changed, self.db, self.user)
        self.assertEqual(caught.exception.status_code, 409)
        self.assertEqual(self._rows()["gemini_api_key"], "secret")
        self.assertEqual(
            self._rows()[SCANNER_REQUEST_TIMEOUT_SETTINGS["gemini"]], "120"
        )

        legacy_request = ScannerConfigurationUpdate(
            provider="gemini",
            model="gemini-flash-latest",
            clear_api_key=True,
        )
        update_scanner_configuration(legacy_request, self.db, self.user)
        self.assertEqual(self._rows()["gemini_api_key"], "")
        self.assertEqual(
            self._rows()[SCANNER_REQUEST_TIMEOUT_SETTINGS["gemini"]], "120"
        )

    def test_approved_configuration_cannot_bypass_test_and_save(self):
        env = {
            "OPENAI_SCANNER_ENABLED": "true",
            "OPENAI_MODEL": "vision-default",
            "OPENAI_ALLOWED_MODELS": "vision-fast",
            "OPENAI_BASE_URL": "http://model-host:11434/v1",
        }
        request = ScannerConfigurationUpdate(
            provider="openai", model="vision-fast"
        )
        with patch.dict(os.environ, env), self.assertRaises(HTTPException) as caught:
            update_scanner_configuration(request, self.db, self.user)
        self.assertEqual(caught.exception.status_code, 409)
        self.assertEqual(self._rows(), {})

    def test_configured_key_can_still_be_removed_without_provider_access(self):
        self.db.add_all(
            [
                UserSetting(
                    user_id=self.user.id,
                    key="scanner_provider",
                    value="gemini",
                ),
                UserSetting(
                    user_id=self.user.id,
                    key="gemini_api_key",
                    value="configured-key",
                ),
            ]
        )
        self.db.commit()
        request = ScannerConfigurationUpdate(
            provider="gemini",
            model="gemini-flash-latest",
            clear_api_key=True,
        )
        update_scanner_configuration(request, self.db, self.user)
        self.assertEqual(self._rows()["gemini_api_key"], "")

    def test_disallowed_model_does_not_partially_change_configuration(self):
        env = {
            "OPENAI_SCANNER_ENABLED": "true",
            "OPENAI_MODEL": "allowed-model",
            "OPENAI_BASE_URL": "http://model-host:11434/v1",
        }
        request = ScannerConfigurationUpdate(provider="openai", model="made-up-model")
        with patch.dict(os.environ, env), self.assertRaises(HTTPException):
            update_scanner_configuration(request, self.db, self.user)
        self.assertEqual(self._rows(), {})

    def test_invalid_installation_model_blocks_runtime_scans(self):
        env = {
            "OPENAI_SCANNER_ENABLED": "true",
            "OPENAI_MODEL": "invalid model with spaces",
            "OPENAI_BASE_URL": "http://model-host:11434/v1",
        }
        self.db.add(
            UserSetting(user_id=self.user.id, key="scanner_provider", value="openai")
        )
        self.db.commit()
        with patch.dict(os.environ, env):
            config = _scanner_configuration(self.db, self.user.id)
            with self.assertRaises(HTTPException) as caught:
                get_provider(self.db, self.user.id)
        self.assertEqual(config["status"], "admin_setup_required")
        self.assertEqual(config["model"], "")
        self.assertEqual(caught.exception.status_code, 400)

    def test_whitespace_only_legacy_key_is_not_ready(self):
        self.db.add(
            UserSetting(user_id=self.user.id, key="gemini_api_key", value="   ")
        )
        self.db.commit()
        config = _scanner_configuration(self.db, self.user.id)
        self.assertEqual(config["status"], "api_key_required")
        self.assertFalse(config["providers"][0]["api_key_configured"])

    def test_connection_test_rejects_text_only_ok_response(self):
        request = ScannerConfigurationUpdate(
            provider="gemini", model="gemini-flash-latest", api_key="test-key"
        )
        with patch.object(
            ScanProvider,
            "generate_text",
            new=AsyncMock(return_value=("OK", None)),
        ), self.assertRaises(HTTPException) as caught:
            asyncio.run(run_scanner_configuration_test(request, self.db, self.user))
        self.assertEqual(caught.exception.status_code, 502)

    def test_connection_test_requires_and_sends_two_valid_images(self):
        request = ScannerConfigurationUpdate(
            provider="gemini", model="gemini-flash-latest", api_key="test-key"
        )
        generate = AsyncMock(return_value=("MAGENTA-GREEN", None))
        with patch.object(ScanProvider, "generate_text", new=generate):
            result = asyncio.run(
                run_scanner_configuration_test(request, self.db, self.user)
            )
        self.assertEqual(
            result,
            {"status": "ready", "saved": False, "visual_verification": True},
        )
        parts = generate.await_args.args[2]
        self.assertNotIn("MAGENTA-GREEN", parts[0]["text"])
        images = [part["image"]["data"] for part in parts if "image" in part]
        self.assertEqual(len(images), 2)
        decoded = [base64.b64decode(encoded, validate=True) for encoded in images]
        self.assertEqual(
            decoded,
            [
                base64.b64decode(SCANNER_TEST_IMAGE_B64, validate=True),
                base64.b64decode(SCANNER_TEST_SECOND_IMAGE_B64, validate=True),
            ],
        )
        parsed = []
        for raw in decoded:
            with Image.open(io.BytesIO(raw)) as image:
                image.load()
                self.assertEqual(image.format, "PNG")
                self.assertGreaterEqual(image.width, 32)
                self.assertGreaterEqual(image.height, 32)
                parsed.append(
                    image.convert("RGB").getpixel(
                        (image.width // 2, image.height // 2)
                    )
                )
        magenta, green = parsed
        self.assertGreater(magenta[0], 200)
        self.assertLess(magenta[1], 20)
        self.assertGreater(magenta[2], 200)
        self.assertLess(green[0], 20)
        self.assertGreater(green[1], 200)
        self.assertLess(green[2], 20)
        self.assertEqual(generate.await_args.kwargs["max_attempts"], 3)

    def test_connection_test_accepts_harmless_answer_formatting(self):
        request = ScannerConfigurationUpdate(
            provider="gemini", model="gemini-flash-latest", api_key="test-key"
        )
        with patch.object(
            ScanProvider,
            "generate_text",
            new=AsyncMock(return_value=(" **MAGENTA - GREEN.** ", None)),
        ):
            result = asyncio.run(
                run_scanner_configuration_test(request, self.db, self.user)
            )
        self.assertEqual(result["status"], "ready")

    def test_endpoint_change_invalidates_saved_capability_proof(self):
        request = ScannerConfigurationUpdate(
            provider="openai",
            model="vision-model",
            save_on_success=True,
        )
        first_endpoint = {
            "OPENAI_SCANNER_ENABLED": "true",
            "OPENAI_MODEL": "vision-model",
            "OPENAI_BASE_URL": "http://endpoint-a:11434/v1",
        }
        second_endpoint = {**first_endpoint, "OPENAI_BASE_URL": "http://endpoint-b:11434/v1"}
        with patch.dict(os.environ, first_endpoint), patch.object(
            ScanProvider,
            "generate_text",
            new=AsyncMock(return_value=("MAGENTA-GREEN", None)),
        ):
            asyncio.run(run_scanner_configuration_test(request, self.db, self.user))
            self.assertEqual(_scanner_configuration(self.db, self.user.id)["status"], "ready")

        with patch.dict(os.environ, second_endpoint):
            config = _scanner_configuration(self.db, self.user.id)
            self.assertEqual(config["status"], "retest_required")
            self.assertEqual(config["visual_verification"], "unverified")

    def test_admin_must_explicitly_accept_degraded_visual_verification(self):
        env = {
            "OPENAI_SCANNER_ENABLED": "true",
            "OPENAI_MODEL": "single-image-model",
            "OPENAI_BASE_URL": "http://model-host:11434/v1",
        }
        draft = dict(
            provider="openai",
            model="single-image-model",
            save_on_success=True,
        )
        generate = AsyncMock(side_effect=[
            ("GREEN-MAGENTA", None),
            ("MAGENTA", None),
        ])
        with patch.dict(os.environ, env), patch.object(
            ScanProvider, "generate_text", new=generate
        ):
            result = asyncio.run(
                run_scanner_configuration_test(
                    ScannerConfigurationUpdate(**draft), self.db, self.user
                )
            )
        self.assertEqual(
            result,
            {
                "status": "degraded_confirmation_required",
                "saved": False,
                "visual_verification": False,
            },
        )
        self.assertEqual(self._rows(), {})

        generate = AsyncMock(side_effect=[
            ("GREEN-MAGENTA", None),
            ("**MAGENTA.**", None),
        ])
        with patch.dict(os.environ, env), patch.object(
            ScanProvider, "generate_text", new=generate
        ):
            result = asyncio.run(
                run_scanner_configuration_test(
                    ScannerConfigurationUpdate(
                        **draft,
                        accept_degraded_visual_verification=True,
                    ),
                    self.db,
                    self.user,
                )
            )
            config = _scanner_configuration(self.db, self.user.id)
            mode = scanner_capability_mode(
                self.db, self.user.id, "openai", "single-image-model"
            )
        self.assertEqual(
            result,
            {"status": "degraded", "saved": True, "visual_verification": False},
        )
        self.assertEqual(mode, SCANNER_CAPABILITY_DEGRADED)
        self.assertEqual(config["status"], "ready")
        self.assertEqual(config["visual_verification"], "disabled")

    def test_known_multiple_image_rejection_can_offer_limited_mode(self):
        env = {
            "OPENAI_SCANNER_ENABLED": "true",
            "OPENAI_MODEL": "single-image-model",
            "OPENAI_BASE_URL": "http://model-host:11434/v1",
        }
        generate = AsyncMock(side_effect=[
            ProviderRequestRejectedError(
                detail="The scanner provider rejected this request.",
                reason="multiple_images_unsupported",
            ),
            ("MAGENTA", None),
        ])
        request = ScannerConfigurationUpdate(
            provider="openai",
            model="single-image-model",
            save_on_success=True,
        )
        with patch.dict(os.environ, env), patch.object(
            ScanProvider, "generate_text", new=generate
        ):
            result = asyncio.run(
                run_scanner_configuration_test(request, self.db, self.user)
            )
        self.assertEqual(result["status"], "degraded_confirmation_required")
        self.assertEqual(generate.await_count, 2)
        self.assertTrue(
            all(call.kwargs["max_attempts"] == 3 for call in generate.await_args_list)
        )
        self.assertEqual(self._rows(), {})

    def test_successful_retest_upgrades_a_saved_degraded_proof(self):
        env = {
            "OPENAI_SCANNER_ENABLED": "true",
            "OPENAI_MODEL": "improved-model",
            "OPENAI_BASE_URL": "http://model-host:11434/v1",
        }
        degraded_request = ScannerConfigurationUpdate(
            provider="openai",
            model="improved-model",
            save_on_success=True,
            accept_degraded_visual_verification=True,
        )
        with patch.dict(os.environ, env), patch.object(
            ScanProvider,
            "generate_text",
            new=AsyncMock(side_effect=[("GREEN-MAGENTA", None), ("MAGENTA", None)]),
        ):
            first = asyncio.run(
                run_scanner_configuration_test(degraded_request, self.db, self.user)
            )
        self.assertEqual(first["status"], "degraded")

        full_request = ScannerConfigurationUpdate(
            provider="openai",
            model="improved-model",
            save_on_success=True,
        )
        with patch.dict(os.environ, env), patch.object(
            ScanProvider,
            "generate_text",
            new=AsyncMock(return_value=("MAGENTA-GREEN", None)),
        ):
            second = asyncio.run(
                run_scanner_configuration_test(full_request, self.db, self.user)
            )
            mode = scanner_capability_mode(
                self.db, self.user.id, "openai", "improved-model"
            )
            config = _scanner_configuration(self.db, self.user.id)

        self.assertEqual(second["status"], "ready")
        self.assertEqual(mode, SCANNER_CAPABILITY_FULL)
        self.assertEqual(config["visual_verification"], "automatic")

    def test_generic_provider_rejection_does_not_claim_limited_capability(self):
        env = {
            "OPENAI_SCANNER_ENABLED": "true",
            "OPENAI_MODEL": "vision-model",
            "OPENAI_BASE_URL": "http://model-host:11434/v1",
        }
        rejected = ProviderRequestRejectedError(
            detail="The scanner endpoint rejected the request.",
            reason="authentication",
        )
        generate = AsyncMock(side_effect=rejected)
        request = ScannerConfigurationUpdate(
            provider="openai",
            model="vision-model",
            save_on_success=True,
        )
        with patch.dict(os.environ, env), patch.object(
            ScanProvider, "generate_text", new=generate
        ), self.assertRaises(ProviderRequestRejectedError) as caught:
            asyncio.run(run_scanner_configuration_test(request, self.db, self.user))
        self.assertIs(caught.exception, rejected)
        self.assertEqual(generate.await_count, 1)
        self.assertEqual(self._rows(), {})

    def test_non_admin_cannot_accept_degraded_mode(self):
        self.user.role = "trainer"
        self.db.commit()
        request = ScannerConfigurationUpdate(
            provider="gemini",
            model="gemini-flash-latest",
            api_key="test-key",
            accept_degraded_visual_verification=True,
        )
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(run_scanner_configuration_test(request, self.db, self.user))
        self.assertEqual(caught.exception.status_code, 403)

    def test_gemini_cannot_be_saved_in_degraded_mode(self):
        request = ScannerConfigurationUpdate(
            provider="gemini",
            model="gemini-flash-latest",
            api_key="test-key",
            save_on_success=True,
            accept_degraded_visual_verification=True,
        )
        generate = AsyncMock(side_effect=[
            ("GREEN-MAGENTA", None),
            ("MAGENTA", None),
        ])
        with patch.object(
            ScanProvider, "generate_text", new=generate
        ), self.assertRaises(HTTPException) as caught:
            asyncio.run(run_scanner_configuration_test(request, self.db, self.user))
        self.assertEqual(caught.exception.status_code, 502)
        self.assertEqual(self._rows(), {})

    def test_new_custom_model_cannot_be_saved_without_a_successful_test(self):
        env = {
            "OPENAI_SCANNER_ENABLED": "true",
            "OPENAI_MODEL": "approved-model",
            "OPENAI_BASE_URL": "http://model-host:11434/v1",
        }
        request = ScannerConfigurationUpdate(
            provider="openai",
            model="new-vision-model",
            custom_model=True,
        )
        with patch.dict(os.environ, env), self.assertRaises(HTTPException) as caught:
            update_scanner_configuration(request, self.db, self.user)
        self.assertEqual(caught.exception.status_code, 422)
        self.assertEqual(self._rows(), {})

    def test_successful_custom_model_test_and_save_is_atomic(self):
        env = {
            "OPENAI_SCANNER_ENABLED": "true",
            "OPENAI_MODEL": "approved-model",
            "OPENAI_BASE_URL": "http://model-host:11434/v1",
        }
        request = ScannerConfigurationUpdate(
            provider="openai",
            model="new-vision-model",
            custom_model=True,
            request_timeout_seconds=180,
            save_on_success=True,
        )
        generate = AsyncMock(return_value=("MAGENTA-GREEN", None))
        with patch.dict(os.environ, env), patch.object(
            ScanProvider, "generate_text", new=generate
        ):
            result = asyncio.run(
                run_scanner_configuration_test(request, self.db, self.user)
            )

        self.assertEqual(
            result,
            {"status": "ready", "saved": True, "visual_verification": True},
        )
        rows = self._rows()
        self.assertEqual(rows["scanner_provider"], "openai")
        self.assertEqual(rows["scanner_model_openai"], "new-vision-model")
        self.assertEqual(rows["scanner_custom_model_openai"], "new-vision-model")
        self.assertIn("scanner_capability_openai", rows)
        with patch.dict(os.environ, env):
            self.assertEqual(get_provider(self.db, self.user.id).model(), "new-vision-model")

    def test_failed_custom_model_test_saves_nothing(self):
        env = {
            "OPENAI_SCANNER_ENABLED": "true",
            "OPENAI_MODEL": "approved-model",
            "OPENAI_BASE_URL": "http://model-host:11434/v1",
        }
        request = ScannerConfigurationUpdate(
            provider="openai",
            model="new-vision-model",
            custom_model=True,
            request_timeout_seconds=180,
            save_on_success=True,
        )
        with patch.dict(os.environ, env), patch.object(
            ScanProvider,
            "generate_text",
            new=AsyncMock(return_value=("GREEN-MAGENTA", None)),
        ), self.assertRaises(HTTPException):
            asyncio.run(run_scanner_configuration_test(request, self.db, self.user))
        self.assertEqual(self._rows(), {})

    def test_custom_model_test_without_save_creates_no_reusable_proof(self):
        env = {
            "OPENAI_SCANNER_ENABLED": "true",
            "OPENAI_MODEL": "approved-model",
            "OPENAI_BASE_URL": "http://model-host:11434/v1",
        }
        test_request = ScannerConfigurationUpdate(
            provider="openai",
            model="new-vision-model",
            custom_model=True,
            save_on_success=False,
        )
        with patch.dict(os.environ, env), patch.object(
            ScanProvider,
            "generate_text",
            new=AsyncMock(return_value=("MAGENTA-GREEN", None)),
        ):
            result = asyncio.run(
                run_scanner_configuration_test(test_request, self.db, self.user)
            )
        self.assertEqual(
            result,
            {"status": "ready", "saved": False, "visual_verification": True},
        )
        self.assertEqual(self._rows(), {})

        save_request = ScannerConfigurationUpdate(
            provider="openai",
            model="new-vision-model",
            custom_model=True,
        )
        with patch.dict(os.environ, env), self.assertRaises(HTTPException) as caught:
            update_scanner_configuration(save_request, self.db, self.user)
        self.assertEqual(caught.exception.status_code, 422)
        self.assertEqual(self._rows(), {})

    def test_normal_user_cannot_test_or_save_a_custom_model(self):
        self.user.role = "trainer"
        self.db.commit()
        env = {
            "OPENAI_SCANNER_ENABLED": "true",
            "OPENAI_MODEL": "approved-model",
            "OPENAI_BASE_URL": "http://model-host:11434/v1",
        }
        request = ScannerConfigurationUpdate(
            provider="openai",
            model="new-vision-model",
            custom_model=True,
            save_on_success=True,
        )
        with patch.dict(os.environ, env), self.assertRaises(HTTPException) as caught:
            asyncio.run(run_scanner_configuration_test(request, self.db, self.user))
        self.assertEqual(caught.exception.status_code, 422)
        self.assertEqual(self._rows(), {})

    def test_normal_user_cannot_reuse_preseeded_custom_model_rows(self):
        self.user.role = "trainer"
        self.db.add_all(
            [
                UserSetting(
                    user_id=self.user.id,
                    key="scanner_provider",
                    value="openai",
                ),
                UserSetting(
                    user_id=self.user.id,
                    key="scanner_model_openai",
                    value="preseeded-custom-model",
                ),
                UserSetting(
                    user_id=self.user.id,
                    key="scanner_custom_model_openai",
                    value="preseeded-custom-model",
                ),
            ]
        )
        self.db.commit()
        env = {
            "OPENAI_SCANNER_ENABLED": "true",
            "OPENAI_MODEL": "approved-model",
            "OPENAI_BASE_URL": "http://model-host:11434/v1",
        }
        request = ScannerConfigurationUpdate(
            provider="openai",
            model="preseeded-custom-model",
            custom_model=True,
            save_on_success=True,
        )
        with patch.dict(os.environ, env), self.assertRaises(HTTPException) as caught:
            asyncio.run(run_scanner_configuration_test(request, self.db, self.user))
        self.assertEqual(caught.exception.status_code, 422)
        with patch.dict(os.environ, env):
            self.assertEqual(get_provider(self.db, self.user.id).model(), "approved-model")

    def test_legacy_settings_contract_never_returns_scanner_secrets(self):
        self.db.add_all(
            [
                UserSetting(
                    user_id=self.user.id,
                    key="gemini_api_key",
                    value="gemini-secret",
                ),
                UserSetting(
                    user_id=self.user.id,
                    key="openai_api_key",
                    value="openai-secret",
                ),
            ]
        )
        self.db.commit()
        result = _get_user_settings(self.db, self.user.id)
        self.assertNotIn("gemini_api_key", result)
        self.assertNotIn("openai_api_key", result)
        self.assertNotIn("gemini-secret", repr(result))
        self.assertNotIn("openai-secret", repr(result))

    def test_anthropic_is_offered_only_when_enabled(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ANTHROPIC_SCANNER_ENABLED", None)
            config = _scanner_configuration(self.db, self.user.id)
        self.assertNotIn("anthropic", [item["id"] for item in config["providers"]])

        env = {
            "ANTHROPIC_SCANNER_ENABLED": "true",
            "ANTHROPIC_ALLOWED_MODELS": "claude-opus-5-5",
        }
        with patch.dict(os.environ, env):
            os.environ.pop("ANTHROPIC_MODEL", None)
            config = _scanner_configuration(self.db, self.user.id)
        anthropic = next(
            item for item in config["providers"] if item["id"] == "anthropic"
        )
        self.assertEqual(anthropic["label"], "Anthropic Claude")
        self.assertTrue(anthropic["requires_api_key"])
        self.assertFalse(anthropic["api_key_configured"])
        self.assertEqual(anthropic["endpoint_type"], "hosted")
        self.assertEqual(anthropic["models"], ["claude-haiku-5-5", "claude-opus-5-5"])
        self.assertEqual(anthropic["default_model"], "claude-haiku-5-5")
        self.assertTrue(anthropic["key_help_url"].startswith("https://"))
        # Enabling a provider does not select it for anyone.
        self.assertEqual(config["provider"], "gemini")

    def test_a_custom_openai_endpoint_does_not_make_anthropic_custom(self):
        env = {
            "ANTHROPIC_SCANNER_ENABLED": "true",
            "OPENAI_SCANNER_ENABLED": "true",
            "OPENAI_BASE_URL": "http://model-host:11434/v1",
        }
        with patch.dict(os.environ, env):
            config = _scanner_configuration(self.db, self.user.id)
        types = {item["id"]: item["endpoint_type"] for item in config["providers"]}
        self.assertEqual(
            types, {"gemini": "hosted", "openai": "custom", "anthropic": "hosted"}
        )

    def test_admin_summary_lists_anthropic_without_secrets(self):
        self.db.add(UserSetting(
            user_id=self.user.id, key="anthropic_api_key", value="sk-ant-stored-secret"
        ))
        self.db.commit()
        env = {
            "ANTHROPIC_SCANNER_ENABLED": "true",
            "ANTHROPIC_MODEL": "claude-haiku-5-5",
            "ANTHROPIC_ALLOWED_MODELS": "claude-opus-5-5",
        }
        with patch.dict(os.environ, env):
            config = _scanner_configuration(self.db, self.user.id, is_admin=True)
        summary = next(
            item for item in config["administrator"]["providers"]
            if item["id"] == "anthropic"
        )
        self.assertEqual(summary, {
            "id": "anthropic",
            "label": "Anthropic Claude",
            "enabled": True,
            "endpoint_type": "hosted",
            "endpoint": "Anthropic Messages API",
            "models": ["claude-haiku-5-5", "claude-opus-5-5"],
            "requires_api_key": True,
        })
        self.assertNotIn("sk-ant-stored-secret", repr(config))
        configured = next(
            item for item in config["providers"] if item["id"] == "anthropic"
        )
        self.assertTrue(configured["api_key_configured"])

        with patch.dict(os.environ, {"ANTHROPIC_SCANNER_ENABLED": "false"}):
            disabled = _scanner_configuration(self.db, self.user.id, is_admin=True)
        summary = next(
            item for item in disabled["administrator"]["providers"]
            if item["id"] == "anthropic"
        )
        self.assertFalse(summary["enabled"])

    def test_anthropic_key_and_model_are_tested_and_saved_atomically(self):
        env = {
            "ANTHROPIC_SCANNER_ENABLED": "true",
            "ANTHROPIC_MODEL": "claude-haiku-5-5",
            "ANTHROPIC_ALLOWED_MODELS": "claude-opus-5-5",
        }
        request = ScannerConfigurationUpdate(
            provider="anthropic",
            model="claude-opus-5-5",
            api_key="sk-ant-x",
            save_on_success=True,
        )
        generate = AsyncMock(return_value=("MAGENTA-GREEN", None))
        with patch.dict(os.environ, env), patch.object(
            ScanProvider, "generate_text", new=generate
        ):
            result = asyncio.run(
                run_scanner_configuration_test(request, self.db, self.user)
            )
            config = _scanner_configuration(self.db, self.user.id)
            provider = get_provider(self.db, self.user.id)
            mode = scanner_capability_mode(
                self.db, self.user.id, "anthropic", "claude-opus-5-5"
            )
        # The key under test is the one sent to the provider.
        self.assertEqual(generate.await_args.args[1], "sk-ant-x")
        rows = self._rows()
        self.assertEqual(rows["scanner_provider"], "anthropic")
        self.assertEqual(rows["scanner_model_anthropic"], "claude-opus-5-5")
        self.assertEqual(rows["scanner_custom_model_anthropic"], "")
        self.assertEqual(rows["anthropic_api_key"], "sk-ant-x")
        self.assertNotIn("openai_api_key", rows)
        self.assertNotIn("gemini_api_key", rows)
        self.assertNotIn("sk-ant-x", repr(result))
        self.assertEqual(
            result,
            {"status": "ready", "saved": True, "visual_verification": True},
        )
        proof = json.loads(rows["scanner_capability_anthropic"])
        self.assertEqual(proof["model"], "claude-opus-5-5")
        self.assertEqual(proof["mode"], "full")
        self.assertNotIn("api.anthropic.com", rows["scanner_capability_anthropic"])
        self.assertEqual(mode, SCANNER_CAPABILITY_FULL)
        self.assertEqual(config["provider"], "anthropic")
        self.assertEqual(config["status"], "ready")
        self.assertEqual(config["visual_verification"], "automatic")
        self.assertEqual(provider.name, "anthropic")
        self.assertEqual(provider.model(), "claude-opus-5-5")

    def test_anthropic_proof_is_bound_to_the_tested_model(self):
        env = {
            "ANTHROPIC_SCANNER_ENABLED": "true",
            "ANTHROPIC_MODEL": "claude-haiku-5-5",
            "ANTHROPIC_ALLOWED_MODELS": "claude-opus-5-5",
        }
        request = ScannerConfigurationUpdate(
            provider="anthropic",
            model="claude-opus-5-5",
            api_key="sk-ant-x",
            save_on_success=True,
        )
        with patch.dict(os.environ, env), patch.object(
            ScanProvider,
            "generate_text",
            new=AsyncMock(return_value=("MAGENTA-GREEN", None)),
        ):
            asyncio.run(run_scanner_configuration_test(request, self.db, self.user))
            self.assertIsNone(scanner_capability_mode(
                self.db, self.user.id, "anthropic", "claude-haiku-5-5"
            ))

    def test_anthropic_key_is_required(self):
        request = ScannerConfigurationUpdate(
            provider="anthropic",
            model="claude-haiku-5-5",
            save_on_success=True,
        )
        generate = AsyncMock()
        with patch.dict(os.environ, {"ANTHROPIC_SCANNER_ENABLED": "true"}), patch.object(
            ScanProvider, "generate_text", new=generate
        ), self.assertRaises(HTTPException) as caught:
            asyncio.run(run_scanner_configuration_test(request, self.db, self.user))
        self.assertEqual(caught.exception.status_code, 422)
        self.assertEqual(
            caught.exception.detail, "An API key is required for this provider."
        )
        self.assertEqual(self._rows(), {})
        generate.assert_not_awaited()

    def test_anthropic_cannot_be_chosen_while_disabled(self):
        request = ScannerConfigurationUpdate(
            provider="anthropic",
            model="claude-haiku-5-5",
            api_key="sk-ant-x",
            save_on_success=True,
        )
        with patch.dict(os.environ, {"ANTHROPIC_SCANNER_ENABLED": "false"}), \
                self.assertRaises(HTTPException) as caught:
            asyncio.run(run_scanner_configuration_test(request, self.db, self.user))
        self.assertEqual(caught.exception.status_code, 422)
        self.assertEqual(self._rows(), {})

    def test_anthropic_cannot_be_saved_in_degraded_mode(self):
        # Claude accepts several images per request. Limited mode exists for
        # OpenAI-compatible servers that cannot, so a failed two-image test
        # here is a failed test, not a reason to save with less accuracy.
        request = ScannerConfigurationUpdate(
            provider="anthropic",
            model="claude-haiku-5-5",
            api_key="sk-ant-x",
            save_on_success=True,
            accept_degraded_visual_verification=True,
        )
        generate = AsyncMock(side_effect=[
            ("GREEN-MAGENTA", None),
            ("MAGENTA", None),
        ])
        with patch.dict(os.environ, {"ANTHROPIC_SCANNER_ENABLED": "true"}), patch.object(
            ScanProvider, "generate_text", new=generate
        ), self.assertRaises(HTTPException) as caught:
            asyncio.run(run_scanner_configuration_test(request, self.db, self.user))
        self.assertEqual(caught.exception.status_code, 502)
        self.assertEqual(self._rows(), {})

    def test_a_rejected_anthropic_key_saves_nothing(self):
        rejected = ProviderRequestRejectedError(
            detail="The Anthropic API key was rejected. Please check it in Settings.",
            reason="authentication",
        )
        request = ScannerConfigurationUpdate(
            provider="anthropic",
            model="claude-haiku-5-5",
            api_key="sk-ant-invalid",
            save_on_success=True,
        )
        generate = AsyncMock(side_effect=rejected)
        with patch.dict(os.environ, {"ANTHROPIC_SCANNER_ENABLED": "true"}), patch.object(
            ScanProvider, "generate_text", new=generate
        ), self.assertRaises(ProviderRequestRejectedError) as caught:
            asyncio.run(run_scanner_configuration_test(request, self.db, self.user))
        self.assertIs(caught.exception, rejected)
        self.assertEqual(generate.await_count, 1)
        self.assertEqual(self._rows(), {})

    def test_disabling_anthropic_after_selection_requires_a_retest(self):
        self.db.add_all([
            UserSetting(user_id=self.user.id, key="scanner_provider", value="anthropic"),
            UserSetting(user_id=self.user.id, key="anthropic_api_key", value="sk-ant-x"),
            UserSetting(user_id=self.user.id, key="gemini_api_key", value="gemini-key"),
        ])
        self.db.commit()
        with patch.dict(os.environ, {"ANTHROPIC_SCANNER_ENABLED": "false"}):
            config = _scanner_configuration(self.db, self.user.id)
            # Settings shows an available choice so the user can recover, but
            # a scan never falls through to Gemini on its own.
            with self.assertRaises(HTTPException) as caught:
                get_provider(self.db, self.user.id)
        self.assertEqual(config["provider"], "gemini")
        self.assertEqual(config["status"], "retest_required")
        self.assertEqual(caught.exception.status_code, 409)

    def test_legacy_settings_contract_never_returns_the_anthropic_key(self):
        self.db.add(UserSetting(
            user_id=self.user.id, key="anthropic_api_key", value="anthropic-secret"
        ))
        self.db.commit()
        result = _get_user_settings(self.db, self.user.id)
        self.assertNotIn("anthropic_api_key", result)
        self.assertNotIn("anthropic-secret", repr(result))

        with self.assertRaises(HTTPException) as read:
            get_setting("anthropic_api_key", self.db, self.user)
        self.assertEqual(read.exception.status_code, 409)
        with self.assertRaises(HTTPException) as written:
            set_setting("anthropic_api_key", {"value": "other"}, self.db, self.user)
        self.assertEqual(written.exception.status_code, 409)
        with self.assertRaises(HTTPException) as bulk:
            update_settings({"anthropic_api_key": "other"}, self.db, self.user)
        self.assertEqual(bulk.exception.status_code, 409)
        self.assertEqual(self._rows()["anthropic_api_key"], "anthropic-secret")

    def test_gemini_fallback_is_opt_in_and_scoped_to_one_user(self):
        other = User(
            username="trainer",
            hashed_password="x",
            role="trainer",
            is_active=True,
        )
        self.db.add(other)
        self.db.commit()

        self.assertFalse(gemini_fallback_enabled(self.db, self.user.id))
        self.assertFalse(gemini_fallback_enabled(self.db, other.id))

        result = update_settings(
            {"scanner_gemini_fallback": True},
            self.db,
            self.user,
        )

        self.assertEqual(result["scanner_gemini_fallback"], "true")
        self.assertTrue(gemini_fallback_enabled(self.db, self.user.id))
        self.assertFalse(gemini_fallback_enabled(self.db, other.id))

    def test_legacy_bulk_update_cannot_bypass_atomic_validation(self):
        with self.assertRaises(HTTPException) as caught:
            update_settings(
                {"scanner_provider": "openai", "scanner_model": "anything"},
                self.db,
                self.user,
            )
        self.assertEqual(caught.exception.status_code, 409)
        self.assertEqual(self._rows(), {})


if __name__ == "__main__":
    unittest.main()
