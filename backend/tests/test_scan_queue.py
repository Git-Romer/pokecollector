import asyncio
import datetime
import os
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

try:
    from fastapi import HTTPException
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from database import Base
    from models import ScanJob, ScanJobItem, ScanQueueUserState, User, UserSetting
    from services import scan_queue, scan_storage
    from services.scan_providers import (
        MAX_SCANNER_REQUEST_TIMEOUT_SECONDS,
        ScanProvider,
        scanner_capability_proof,
    )
    from services.scan_queue import (
        ClaimedScanItem,
        claim_next_scan_item,
        complete_claim,
        fail_claim,
        purge_expired_scan_jobs,
        recover_expired_leases,
        resolve_scan_item,
        retry_scan_item,
        job_progress,
        complete_claim_group,
    )

    DEPS_AVAILABLE = True
except ModuleNotFoundError:
    DEPS_AVAILABLE = False


@unittest.skipUnless(DEPS_AVAILABLE, "SQLAlchemy is not installed")
class ScanQueueTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"SCAN_UPLOAD_DIR": self.temp_dir.name})
        self.env.start()
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        # Mirror production (database.SessionLocal is autoflush=False), so the
        # job-status tests below fail if the status refresh stops flushing.
        self.Session = sessionmaker(bind=self.engine, autoflush=False)
        self.db = self.Session()
        self.users = [
            User(username="queue-a", hashed_password="x"),
            User(username="queue-b", hashed_password="x"),
        ]
        self.db.add_all(self.users)
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        self.env.stop()
        self.temp_dir.cleanup()

    def _job(self, user, *, positions=(0,), created_at=None, expires_at=None):
        now = created_at or datetime.datetime.utcnow()
        job = ScanJob(
            user_id=user.id,
            status="pending",
            created_at=now,
            updated_at=now,
            expires_at=expires_at or now + datetime.timedelta(days=14),
        )
        self.db.add(job)
        self.db.flush()
        if self.db.get(ScanQueueUserState, user.id) is None:
            self.db.add(ScanQueueUserState(user_id=user.id))
        for position in positions:
            self.db.add(
                ScanJobItem(
                    job_id=job.id,
                    user_id=user.id,
                    position=position,
                    image_path=f"{job.id}/{position}.jpg",
                    content_type="image/jpeg",
                    byte_size=4,
                    status="pending",
                    resolved=False,
                    attempts=0,
                    transient_failures=0,
                    next_attempt_at=now,
                    created_at=now,
                    updated_at=now,
                )
            )
        self.db.commit()
        return job

    def _select_openai_then_disable_it(self, user):
        self.db.add(
            UserSetting(
                user_id=user.id,
                key="scanner_provider",
                value="openai",
            )
        )
        self.db.commit()

    def test_completing_single_item_marks_job_done_in_same_session(self):
        job = self._job(self.users[0], positions=(0,))
        claim = claim_next_scan_item(self.db)

        self.assertTrue(complete_claim(
            self.db,
            claim,
            {"recognized": {"name": "A"}, "matches": []},
        ))
        # The completion happens in this session: the status query in
        # _refresh_job_status must see the flushed item and close the job now,
        # not leave a stale running job behind.
        self.assertEqual(job.status, "done")
        self.assertIsNotNone(job.finished_at)

    def test_job_stays_pending_until_every_item_completes(self):
        job = self._job(self.users[0], positions=(0, 1))
        first = claim_next_scan_item(self.db)

        self.assertTrue(complete_claim(
            self.db,
            first,
            {"recognized": {"name": "A"}, "matches": []},
        ))
        self.assertEqual(job.status, "pending")
        self.assertIsNone(job.finished_at)

    def test_dispatch_rotates_between_users(self):
        self._job(self.users[0], positions=(0, 1))
        self._job(self.users[1], positions=(0,))

        first = claim_next_scan_item(self.db)
        first_item = self.db.get(ScanJobItem, first.item_id)
        self.assertEqual(first_item.user_id, self.users[0].id)
        complete_claim(self.db, first, {"recognized": {"name": "A"}, "matches": []})

        second = claim_next_scan_item(self.db)
        second_item = self.db.get(ScanJobItem, second.item_id)
        self.assertEqual(second_item.user_id, self.users[1].id)

    def test_lease_covers_the_slowest_supported_recognition_path(self):
        # One individual scan may use three extraction attempts followed by two
        # visual-verification attempts. Preserve five minutes for backoff,
        # reference downloads, and database work around those provider calls.
        minimum = 5 * MAX_SCANNER_REQUEST_TIMEOUT_SECONDS + 5 * 60
        self.assertGreaterEqual(scan_queue.LEASE_SECONDS, minimum)

    def test_batch_claim_groups_four_photos_and_keeps_forced_single_out(self):
        self._job(self.users[0], positions=(0, 1, 2, 3, 4))
        items = self.db.query(ScanJobItem).order_by(ScanJobItem.position).all()
        for item in items:
            item.batch_mode = True
        items[1].batch_mode = False
        self.db.commit()

        claim = claim_next_scan_item(self.db)

        self.assertTrue(claim.composite)
        self.assertEqual(claim.all_item_ids, (items[0].id, items[2].id, items[3].id, items[4].id))
        self.assertEqual(items[1].status, "pending")
        self.assertTrue(complete_claim_group(
            self.db,
            claim,
            [{"recognized": {"name": str(index)}, "matches": []} for index in range(4)],
        ))
        self.assertEqual(items[1].status, "pending")

    def test_endpoint_change_blocks_an_already_queued_composite(self):
        user = self.users[0]
        model = "vision-model"
        first = {
            "OPENAI_SCANNER_ENABLED": "true",
            "OPENAI_MODEL": model,
            "OPENAI_BASE_URL": "http://endpoint-a:11434/v1",
        }
        second = {**first, "OPENAI_BASE_URL": "http://endpoint-b:11434/v1"}
        with patch.dict(os.environ, first):
            proof = scanner_capability_proof("openai", model, "full")
        self.db.add_all([
            UserSetting(user_id=user.id, key="scanner_provider", value="openai"),
            UserSetting(user_id=user.id, key="scanner_model_openai", value=model),
            UserSetting(
                user_id=user.id,
                key="scanner_capability_openai",
                value=proof,
            ),
        ])
        self.db.commit()
        recognize = AsyncMock(return_value={})

        with patch.dict(os.environ, second), patch(
            "api.recognize.recognize_composite_card_info", new=recognize
        ), self.assertRaises(scan_queue.PermanentScanError) as caught:
            asyncio.run(
                scan_queue.default_composite_processor(
                    self.db,
                    user.id,
                    [b"first", b"second"],
                    ["image/jpeg", "image/jpeg"],
                )
            )

        self.assertIn("Test and save", str(caught.exception))
        recognize.assert_not_awaited()

    def test_capability_downgrade_requeues_an_existing_composite_individually(self):
        user = self.users[0]
        model = "vision-model"
        env = {
            "OPENAI_SCANNER_ENABLED": "true",
            "OPENAI_MODEL": model,
            "OPENAI_BASE_URL": "http://endpoint:11434/v1",
            "OPENAI_API_KEY_REQUIRED": "false",
        }
        with patch.dict(os.environ, env):
            full_proof = scanner_capability_proof("openai", model, "full")
            degraded_proof = scanner_capability_proof("openai", model, "degraded")
        self.db.add_all([
            UserSetting(user_id=user.id, key="scanner_provider", value="openai"),
            UserSetting(user_id=user.id, key="scanner_model_openai", value=model),
            UserSetting(
                user_id=user.id,
                key="scanner_capability_openai",
                value=full_proof,
            ),
        ])
        self._job(user, positions=(0, 1, 2))
        items = self.db.query(ScanJobItem).order_by(ScanJobItem.position).all()
        for item in items:
            item.batch_mode = True
        self.db.commit()
        claim = claim_next_scan_item(self.db)
        self.assertTrue(claim.composite)

        capability = (
            self.db.query(UserSetting)
            .filter(
                UserSetting.user_id == user.id,
                UserSetting.key == "scanner_capability_openai",
            )
            .one()
        )
        capability.value = degraded_proof
        self.db.commit()
        recognize = AsyncMock()

        with patch.dict(os.environ, env), patch(
            "api.recognize.recognize_composite_card_info", new=recognize
        ):
            results = asyncio.run(
                scan_queue.default_composite_processor(
                    self.db,
                    user.id,
                    [b"first", b"second", b"third"],
                    ["image/jpeg"] * 3,
                )
            )

        self.assertEqual(results, [None, None, None])
        recognize.assert_not_awaited()
        self.assertTrue(complete_claim_group(self.db, claim, results))
        self.db.expire_all()
        items = self.db.query(ScanJobItem).order_by(ScanJobItem.position).all()
        self.assertEqual([item.status for item in items], ["pending"] * 3)
        self.assertEqual([item.batch_mode for item in items], [False] * 3)
        self.assertFalse(claim_next_scan_item(self.db).composite)

    def test_disabled_selected_provider_blocks_already_queued_individual_photo(self):
        user = self.users[0]
        self._select_openai_then_disable_it(user)
        generate = AsyncMock()

        with patch.dict(os.environ, {"OPENAI_SCANNER_ENABLED": "false"}), patch.object(
            ScanProvider, "generate_text", new=generate
        ), self.assertRaises(HTTPException) as caught:
            asyncio.run(
                scan_queue.default_scan_processor(
                    self.db,
                    user.id,
                    b"stored-card-photo",
                    "image/jpeg",
                    job_id=12,
                    item_id=34,
                )
            )

        self.assertEqual(caught.exception.status_code, 409)
        self.assertIsInstance(
            scan_queue._scan_error_from_http(caught.exception),
            scan_queue.PermanentScanError,
        )
        generate.assert_not_awaited()

    def test_cached_retry_still_requires_current_endpoint_proof(self):
        user = self.users[0]
        model = "vision-model"
        first = {
            "OPENAI_SCANNER_ENABLED": "true",
            "OPENAI_MODEL": model,
            "OPENAI_BASE_URL": "http://endpoint-a:11434/v1",
            "OPENAI_API_KEY_REQUIRED": "false",
        }
        second = {**first, "OPENAI_BASE_URL": "http://endpoint-b:11434/v1"}
        with patch.dict(os.environ, first):
            proof = scanner_capability_proof("openai", model, "full")
        self.db.add_all([
            UserSetting(user_id=user.id, key="scanner_provider", value="openai"),
            UserSetting(user_id=user.id, key="scanner_model_openai", value=model),
            UserSetting(
                user_id=user.id,
                key="scanner_capability_openai",
                value=proof,
            ),
        ])
        self.db.commit()
        matcher = AsyncMock()

        with patch.dict(os.environ, second), patch(
            "services.scan_queue._load_recognition_cache",
            return_value={34: {"name": "Cached"}},
        ) as load_cache, patch(
            "api.recognize.match_card_info", new=matcher
        ), self.assertRaises(HTTPException) as caught:
            asyncio.run(
                scan_queue.default_scan_processor(
                    self.db,
                    user.id,
                    b"stored-card-photo",
                    "image/jpeg",
                    job_id=12,
                    item_id=34,
                    lease_token="lease",
                    reuse_recognition_cache=True,
                )
            )

        self.assertEqual(caught.exception.status_code, 409)
        load_cache.assert_not_called()
        matcher.assert_not_awaited()

    def test_cached_retry_still_requires_current_credential(self):
        user = self.users[0]
        provider = MagicMock()
        provider.name = "openai"
        provider.model.return_value = "vision-model"
        provider.credential.return_value = ""
        provider.requires_credential.return_value = True
        provider.missing_credential_message.return_value = "Missing scanner credential."
        matcher = AsyncMock()

        with patch(
            "services.scan_providers.get_provider", return_value=provider
        ), patch(
            "services.scan_providers.require_scanner_capability_mode",
            return_value="full",
        ), patch(
            "services.scan_queue._load_recognition_cache",
            return_value={34: {"name": "Cached"}},
        ) as load_cache, patch(
            "api.recognize.match_card_info", new=matcher
        ), self.assertRaises(HTTPException) as caught:
            asyncio.run(
                scan_queue.default_scan_processor(
                    self.db,
                    user.id,
                    b"stored-card-photo",
                    "image/jpeg",
                    job_id=12,
                    item_id=34,
                    lease_token="lease",
                    reuse_recognition_cache=True,
                )
            )

        self.assertEqual(caught.exception.status_code, 400)
        load_cache.assert_not_called()
        matcher.assert_not_awaited()

    def test_disabled_selected_provider_blocks_already_queued_composite_photos(self):
        user = self.users[0]
        self._select_openai_then_disable_it(user)
        generate = AsyncMock()

        with patch.dict(os.environ, {"OPENAI_SCANNER_ENABLED": "false"}), patch.object(
            ScanProvider, "generate_text", new=generate
        ), self.assertRaises(HTTPException) as caught:
            asyncio.run(
                scan_queue.default_composite_processor(
                    self.db,
                    user.id,
                    [b"first-photo", b"second-photo"],
                    ["image/jpeg", "image/jpeg"],
                    job_id=12,
                    item_ids=[34, 35],
                )
            )

        self.assertEqual(caught.exception.status_code, 409)
        self.assertIsInstance(
            scan_queue._scan_error_from_http(caught.exception),
            scan_queue.PermanentScanError,
        )
        generate.assert_not_awaited()

    def test_catalogue_retry_reuses_individual_recognition(self):
        from api.recognize import CatalogueUnavailableHTTPException

        job = self._job(self.users[0])
        job_dir = scan_storage.scan_upload_root() / str(job.id)
        job_dir.mkdir()
        (job_dir / "0.jpg").write_bytes(b"safe-jpeg")
        claim = claim_next_scan_item(self.db)
        fresh_recognition_calls = 0

        async def recognize(*_args, on_recognized=None, **_kwargs):
            nonlocal fresh_recognition_calls
            fresh_recognition_calls += 1
            card_info = {"name": "Sandshrew", "number_local": "27", "language": "en"}
            on_recognized(card_info)
            raise CatalogueUnavailableHTTPException()

        matcher = AsyncMock(return_value={
            "recognized": {"name": "Sandshrew", "number_local": "27", "language": "en"},
            "matches": [],
        })

        provider = MagicMock()
        provider.name = "gemini"
        provider.model.return_value = "gemini-flash-latest"
        provider.rate_limit_scope.return_value = MagicMock(
            __enter__=MagicMock(return_value=None),
            __exit__=MagicMock(return_value=False),
        )
        with patch("database.SessionLocal", self.Session), patch(
            "services.scan_providers.get_provider", return_value=provider
        ), patch(
            "services.scan_trace.create_scan_trace", return_value=MagicMock()
        ), patch(
            "api.recognize.recognize_sanitized_card", new=AsyncMock(side_effect=recognize)
        ) as recognize_mock, patch(
            "api.recognize.match_card_info", new=matcher
        ):
            asyncio.run(scan_queue.process_claimed_scan_item(claim))

            self.db.expire_all()
            item = self.db.get(ScanJobItem, claim.item_id)
            self.assertEqual(item.status, "retrying")
            self.assertEqual(item.retry_reason, "catalogue_unavailable")
            self.assertEqual(item.recognized["name"], "Sandshrew")
            item.next_attempt_at = datetime.datetime.utcnow() - datetime.timedelta(seconds=1)
            self.db.commit()

            retry_claim = claim_next_scan_item(self.db)
            self.assertEqual(
                retry_claim.recognition_cache_item_ids,
                (claim.item_id,),
            )
            asyncio.run(scan_queue.process_claimed_scan_item(retry_claim))

        self.db.expire_all()
        item = self.db.get(ScanJobItem, claim.item_id)
        self.assertEqual(item.status, "done")
        self.assertEqual(recognize_mock.await_count, 1)
        self.assertEqual(fresh_recognition_calls, 1)
        self.assertEqual(
            recognize_mock.await_args.kwargs["rate_limit_priority"],
            "background",
        )
        matcher.assert_awaited_once()
        self.assertEqual(matcher.await_args.args[1]["name"], "Sandshrew")

    def test_other_failure_discards_individual_recognition_cache(self):
        job = self._job(self.users[0])
        job_dir = scan_storage.scan_upload_root() / str(job.id)
        job_dir.mkdir()
        (job_dir / "0.jpg").write_bytes(b"safe-jpeg")
        claim = claim_next_scan_item(self.db)
        recognition_calls = 0

        async def recognize(*_args, on_recognized=None, **_kwargs):
            nonlocal recognition_calls
            recognition_calls += 1
            card_info = {"name": "Sandshrew", "number_local": "27", "language": "en"}
            on_recognized(card_info)
            if recognition_calls == 1:
                raise HTTPException(status_code=500, detail="matching failed")
            return {"recognized": card_info, "matches": []}

        provider = MagicMock()
        provider.name = "gemini"
        provider.model.return_value = "gemini-flash-latest"
        provider.rate_limit_scope.return_value = MagicMock(
            __enter__=MagicMock(return_value=None),
            __exit__=MagicMock(return_value=False),
        )
        with patch("database.SessionLocal", self.Session), patch(
            "services.scan_providers.get_provider", return_value=provider
        ), patch(
            "services.scan_trace.create_scan_trace", return_value=MagicMock()
        ), patch(
            "api.recognize.recognize_sanitized_card", new=AsyncMock(side_effect=recognize)
        ):
            asyncio.run(scan_queue.process_claimed_scan_item(claim))

            self.db.expire_all()
            item = self.db.get(ScanJobItem, claim.item_id)
            self.assertEqual(item.status, "retrying")
            self.assertIsNone(item.recognized)
            item.next_attempt_at = datetime.datetime.utcnow() - datetime.timedelta(seconds=1)
            self.db.commit()

            retry_claim = claim_next_scan_item(self.db)
            asyncio.run(scan_queue.process_claimed_scan_item(retry_claim))

        self.assertEqual(recognition_calls, 2)

    def test_catalogue_retry_reuses_composite_recognition(self):
        from api.recognize import CatalogueUnavailableHTTPException

        job = self._job(self.users[0], positions=(0, 1))
        items = self.db.query(ScanJobItem).order_by(ScanJobItem.position).all()
        for item in items:
            item.batch_mode = True
        self.db.commit()
        job_dir = scan_storage.scan_upload_root() / str(job.id)
        job_dir.mkdir()
        for position in range(2):
            (job_dir / f"{position}.jpg").write_bytes(b"safe-jpeg")
        claim = claim_next_scan_item(self.db)
        recognized = {
            0: {"name": "Sandshrew", "number_local": "27", "language": "en"},
            1: {"name": "Pikachu", "number_local": "25", "language": "en"},
        }
        recognize = AsyncMock(return_value=recognized)
        matcher = AsyncMock(side_effect=CatalogueUnavailableHTTPException())
        provider = MagicMock()
        provider.name = "gemini"
        provider.model.return_value = "gemini-flash-latest"
        provider.credential.return_value = "key"
        provider.requires_credential.return_value = True
        provider.rate_limit_scope.return_value = MagicMock(
            __enter__=MagicMock(return_value=None),
            __exit__=MagicMock(return_value=False),
        )

        with patch("database.SessionLocal", self.Session), patch(
            "services.scan_providers.get_provider", return_value=provider
        ), patch(
            "services.scan_providers.require_scanner_capability_mode", return_value="full"
        ), patch(
            "services.scan_trace.create_scan_trace", return_value=MagicMock()
        ), patch(
            "services.card_composite.build_composite", return_value=b"composite"
        ), patch(
            "api.recognize.recognize_composite_card_info", new=recognize
        ), patch(
            "api.recognize.match_composite_card_info", new=matcher
        ):
            asyncio.run(scan_queue.process_claimed_scan_item(claim))

            self.db.expire_all()
            items = self.db.query(ScanJobItem).order_by(ScanJobItem.position).all()
            self.assertEqual([item.status for item in items], ["retrying", "retrying"])
            self.assertEqual([item.recognized["name"] for item in items], ["Sandshrew", "Pikachu"])
            for item in items:
                item.next_attempt_at = datetime.datetime.utcnow() - datetime.timedelta(seconds=1)
            self.db.commit()

            retry_claim = claim_next_scan_item(self.db)
            matcher.side_effect = None
            matcher.return_value = {
                "recognized": {},
                "matches": [{"id": "candidate"}],
                "_identity_confident": True,
            }
            asyncio.run(scan_queue.process_claimed_scan_item(retry_claim))

        self.assertEqual(recognize.await_count, 1)
        self.db.expire_all()
        items = self.db.query(ScanJobItem).order_by(ScanJobItem.position).all()
        self.assertEqual([item.status for item in items], ["done", "done"])

    def test_composite_positions_share_catalogue_request_budget(self):
        user = self.users[0]
        recognized = {
            0: {
                "name": "Alpha-Beta Gamma Delta GX",
                "name_en": "Omega-Beta Zeta Theta GX",
                "language": "de",
                "number_local": "1",
            },
            1: {
                "name": "Alpha-Beta Kappa Lambda GX",
                "name_en": "Omega-Beta Sigma Theta GX",
                "language": "de",
                "number_local": "2",
            },
            2: {
                "name": "Alpha-Beta Delta Epsilon GX",
                "name_en": "Omega-Beta Rho Theta GX",
                "language": "de",
                "number_local": "3",
            },
        }
        provider = MagicMock()
        provider.name = "gemini"
        provider.model.return_value = "gemini-flash-latest"
        provider.credential.return_value = None
        provider.requires_credential.return_value = False
        provider.rate_limit_scope.return_value = MagicMock(
            __enter__=MagicMock(return_value=None),
            __exit__=MagicMock(return_value=False),
        )
        recognize = AsyncMock(return_value=recognized)
        fallback = AsyncMock(return_value=([], True))

        with patch(
            "services.scan_providers.get_provider", return_value=provider
        ), patch(
            "services.scan_providers.require_scanner_capability_mode",
            return_value="full",
        ), patch(
            "services.scan_trace.create_scan_trace",
            side_effect=lambda *args, **kwargs: MagicMock(),
        ), patch(
            "services.card_composite.build_composite", return_value=b"composite"
        ), patch(
            "api.recognize.recognize_composite_card_info", new=recognize
        ), patch(
            "api.recognize._api_search_fallback", new=fallback
        ):
            results = asyncio.run(
                scan_queue.default_composite_processor(
                    self.db,
                    user.id,
                    [b"first", b"second", b"third"],
                    ["image/jpeg"] * 3,
                )
            )

        self.assertEqual(results, [None, None, None])
        self.assertEqual(fallback.await_count, 12)

    def test_composite_positions_share_catalogue_fallback_deadline(self):
        user = self.users[0]
        recognized = {
            0: {"name": "Pikachu", "language": "en", "number_local": "25"},
            1: {"name": "Charizard", "language": "en", "number_local": "4"},
        }
        provider = MagicMock()
        provider.name = "gemini"
        provider.model.return_value = "gemini-flash-latest"
        provider.credential.return_value = None
        provider.requires_credential.return_value = False
        provider.rate_limit_scope.return_value = MagicMock(
            __enter__=MagicMock(return_value=None),
            __exit__=MagicMock(return_value=False),
        )
        recognize = AsyncMock(return_value=recognized)
        calls = 0
        cancelled = []

        async def delayed_fallback(*args):
            nonlocal calls
            calls += 1
            try:
                await asyncio.sleep(0.015 if calls == 1 else 0.07)
            except asyncio.CancelledError:
                cancelled.append(calls)
                raise
            return [], True

        fallback = AsyncMock(side_effect=delayed_fallback)
        with patch(
            "api.recognize.CATALOGUE_FALLBACK_TOTAL_TIMEOUT_SECONDS", 0.08
        ), patch(
            "services.scan_providers.get_provider", return_value=provider
        ), patch(
            "services.scan_providers.require_scanner_capability_mode",
            return_value="full",
        ), patch(
            "services.scan_trace.create_scan_trace",
            side_effect=lambda *args, **kwargs: MagicMock(),
        ), patch(
            "services.card_composite.build_composite", return_value=b"composite"
        ), patch(
            "api.recognize.recognize_composite_card_info", new=recognize
        ), patch(
            "api.recognize._api_search_fallback", new=fallback
        ):
            results = asyncio.run(
                scan_queue.default_composite_processor(
                    self.db,
                    user.id,
                    [b"first", b"second"],
                    ["image/jpeg"] * 2,
                )
            )

        self.assertEqual(results, [None, None])
        self.assertEqual(fallback.await_count, 2)
        self.assertEqual(cancelled, [2])

    def test_unclear_composite_position_retries_without_confident_siblings(self):
        self._job(self.users[0], positions=(0, 1, 2, 3))
        items = self.db.query(ScanJobItem).order_by(ScanJobItem.position).all()
        for item in items:
            item.batch_mode = True
        self.db.commit()

        composite_claim = claim_next_scan_item(self.db)
        def confident(name):
            return {
                "recognized": {"name": name, "number": "25"},
                "matches": [{"id": f"card-{name}"}],
            }
        self.assertTrue(complete_claim_group(
            self.db,
            composite_claim,
            [confident("A"), None, confident("C"), confident("D")],
        ))
        self.db.expire_all()
        items = self.db.query(ScanJobItem).order_by(ScanJobItem.position).all()
        self.assertEqual([item.status for item in items], ["done", "pending", "done", "done"])
        self.assertFalse(items[1].batch_mode)

        fallback_claim = claim_next_scan_item(self.db)
        self.assertEqual(fallback_claim.all_item_ids, (items[1].id,))
        fail_claim(self.db, fallback_claim, "429", transient=True)
        self.db.expire_all()
        items = self.db.query(ScanJobItem).order_by(ScanJobItem.position).all()
        self.assertEqual([item.status for item in items], ["done", "retrying", "done", "done"])
        self.assertEqual([item.transient_failures for item in items], [0, 1, 0, 0])

    def test_stale_lease_cannot_complete_an_item(self):
        self._job(self.users[0])
        claim = claim_next_scan_item(self.db)

        self.assertFalse(
            complete_claim(
                self.db,
                ClaimedScanItem(item_id=claim.item_id, lease_token="wrong"),
                {"recognized": {}, "matches": []},
            )
        )
        self.assertTrue(complete_claim(self.db, claim, {"recognized": {}, "matches": []}))

    def test_expired_processing_lease_is_recovered(self):
        self._job(self.users[0])
        claim = claim_next_scan_item(self.db)
        item = self.db.get(ScanJobItem, claim.item_id)
        item.recognized = {"name": "Interrupted"}
        item.lease_expires_at = datetime.datetime.utcnow() - datetime.timedelta(seconds=1)
        self.db.commit()

        self.assertEqual(recover_expired_leases(self.db), 1)
        self.db.refresh(item)
        self.assertEqual(item.status, "retrying")
        self.assertIsNone(item.lease_token)
        self.assertIsNone(item.recognized)

    def test_expired_lease_cannot_read_write_or_clear_recognition_cache(self):
        self._job(self.users[0])
        claim = claim_next_scan_item(self.db)
        item = self.db.get(ScanJobItem, claim.item_id)
        item.recognized = {"name": "Original"}
        item.lease_expires_at = datetime.datetime.utcnow() - datetime.timedelta(seconds=1)
        self.db.commit()

        self.assertEqual(
            scan_queue._load_recognition_cache(
                self.db,
                [item.id],
                claim.lease_token,
            ),
            {},
        )
        with patch("database.SessionLocal", self.Session):
            with self.assertRaises(RuntimeError):
                scan_queue._persist_recognition_cache(
                    {item.id: {"name": "Stale write"}},
                    claim.lease_token,
                )
            scan_queue._clear_recognition_cache(claim)

        self.db.expire_all()
        self.assertEqual(self.db.get(ScanJobItem, item.id).recognized["name"], "Original")

    def test_expired_individual_lease_never_starts_processing(self):
        self._job(self.users[0])
        claim = claim_next_scan_item(self.db)
        item = self.db.get(ScanJobItem, claim.item_id)
        item.lease_expires_at = datetime.datetime.utcnow() - datetime.timedelta(seconds=1)
        self.db.commit()
        processor = AsyncMock()

        with patch("database.SessionLocal", self.Session):
            asyncio.run(
                scan_queue.process_claimed_scan_item(
                    claim,
                    processor=processor,
                )
            )

        processor.assert_not_awaited()

    def test_expired_composite_lease_never_starts_processing(self):
        self._job(self.users[0], positions=(0, 1))
        items = self.db.query(ScanJobItem).order_by(ScanJobItem.position).all()
        for queued_item in items:
            queued_item.batch_mode = True
        self.db.commit()
        claim = claim_next_scan_item(self.db)
        for item in items:
            item.lease_expires_at = datetime.datetime.utcnow() - datetime.timedelta(seconds=1)
        self.db.commit()
        composite_processor = AsyncMock()

        with patch("database.SessionLocal", self.Session):
            asyncio.run(
                scan_queue.process_claimed_scan_item(
                    claim,
                    composite_processor=composite_processor,
                )
            )

        composite_processor.assert_not_awaited()

    def test_transient_failure_does_not_consume_recognition_attempts(self):
        self._job(self.users[0])
        claim = claim_next_scan_item(self.db)

        fail_claim(self.db, claim, "429", transient=True)
        item = self.db.get(ScanJobItem, claim.item_id)
        self.assertEqual(item.status, "retrying")
        self.assertEqual(item.attempts, 0)
        self.assertEqual(item.transient_failures, 1)

    def test_only_catalogue_retry_claims_are_allowed_to_reuse_recognition(self):
        self._job(self.users[0])
        item = self.db.query(ScanJobItem).one()
        item.status = "retrying"
        item.recognized = {"name": "Interrupted"}
        item.retry_reason = None
        item.next_attempt_at = datetime.datetime.utcnow()
        self.db.commit()

        claim = claim_next_scan_item(self.db)

        self.assertEqual(claim.recognition_cache_item_ids, ())

    def test_provider_retry_delay_and_reason_are_persisted(self):
        self._job(self.users[0])
        claim = claim_next_scan_item(self.db)
        before = datetime.datetime.utcnow()

        fail_claim(
            self.db,
            claim,
            "daily quota",
            transient=True,
            retry_after_seconds=3600,
            retry_reason="daily_quota",
        )

        item = self.db.get(ScanJobItem, claim.item_id)
        self.assertEqual(item.retry_reason, "daily_quota")
        self.assertGreaterEqual(
            item.next_attempt_at,
            before + datetime.timedelta(seconds=3599),
        )

    def test_provider_retry_delay_overrides_generic_backoff_exactly(self):
        self._job(self.users[0])
        item = self.db.query(ScanJobItem).one()
        item.transient_failures = 4
        self.db.commit()
        claim = claim_next_scan_item(self.db)
        before = datetime.datetime.utcnow()

        fail_claim(
            self.db,
            claim,
            "daily quota",
            transient=True,
            retry_after_seconds=21,
            retry_reason="daily_quota",
        )

        self.db.refresh(item)
        scheduled_delay = (item.next_attempt_at - before).total_seconds()
        self.assertGreaterEqual(scheduled_delay, 20.9)
        self.assertLess(scheduled_delay, 22)

    def test_recognition_failure_stops_after_three_attempts(self):
        job = self._job(self.users[0])
        item = self.db.query(ScanJobItem).one()
        job_dir = scan_storage.scan_upload_root() / str(job.id)
        job_dir.mkdir()
        image = job_dir / "0.jpg"
        image.write_bytes(b"jpeg")
        for expected in (1, 2, 3):
            item.status = "pending"
            item.next_attempt_at = datetime.datetime.utcnow()
            self.db.commit()
            claim = claim_next_scan_item(self.db)
            fail_claim(self.db, claim, "unreadable", transient=False)
            item = self.db.get(ScanJobItem, item.id)
            self.assertEqual(item.attempts, expected)
        self.assertEqual(item.status, "failed")
        self.assertTrue(image.exists())
        self.assertEqual(item.image_path, f"{job.id}/0.jpg")

    def test_failed_item_can_be_retried_as_a_fresh_recognition_cycle(self):
        job = self._job(self.users[0])
        item = self.db.query(ScanJobItem).one()
        job_dir = scan_storage.scan_upload_root() / str(job.id)
        job_dir.mkdir()
        (job_dir / "0.jpg").write_bytes(b"jpeg")
        item.status = "failed"
        item.attempts = 3
        item.transient_failures = 2
        item.error = "unreadable"
        item.recognized = {"name": "Wrong"}
        item.matches = []
        job.status = "failed"
        job.finished_at = datetime.datetime.utcnow()
        self.db.commit()

        retry_scan_item(self.db, item)

        self.assertEqual(item.status, "pending")
        self.assertEqual(item.attempts, 0)
        self.assertEqual(item.transient_failures, 0)
        self.assertIsNone(item.error)
        self.assertIsNone(item.recognized)
        self.assertIsNone(item.matches)
        self.assertFalse(item.batch_mode)
        self.assertEqual(job.status, "pending")
        self.assertIsNone(job.finished_at)

    def test_progress_counts_only_reviewable_items_as_attention(self):
        job = self._job(self.users[0], positions=(0, 1, 2, 3))
        items = self.db.query(ScanJobItem).order_by(ScanJobItem.position).all()
        items[0].status = "done"
        items[1].status = "failed"
        items[2].status = "retrying"
        retry_at = datetime.datetime.utcnow() + datetime.timedelta(minutes=30)
        items[2].next_attempt_at = retry_at
        items[2].retry_reason = "daily_quota"
        items[3].status = "done"
        items[3].resolved = True
        self.db.commit()

        progress = job_progress(self.db, job)

        self.assertEqual(progress["processed"], 3)
        self.assertEqual(progress["active"], 1)
        self.assertEqual(progress["attention"], 2)
        self.assertEqual(progress["failed_attention"], 1)
        self.assertEqual(progress["unresolved"], 2)
        self.assertEqual(progress["next_retry_at"], retry_at.isoformat())
        self.assertEqual(progress["retry_reason"], "daily_quota")

    def test_resolve_removes_the_review_photo_immediately(self):
        job = self._job(self.users[0])
        item = self.db.query(ScanJobItem).one()
        job_dir = scan_storage.scan_upload_root() / str(job.id)
        job_dir.mkdir()
        image = job_dir / "0.jpg"
        image.write_bytes(b"jpeg")
        item.image_path = f"{job.id}/0.jpg"
        item.status = "done"
        self.db.commit()

        resolve_scan_item(self.db, item)

        self.assertFalse(image.exists())
        self.assertTrue(item.resolved)
        self.assertIsNone(item.image_path)

    def test_expiry_removes_active_jobs_and_every_photo_after_fourteen_days(self):
        old = datetime.datetime.utcnow() - datetime.timedelta(days=15)
        job = self._job(self.users[0], created_at=old, expires_at=old + datetime.timedelta(days=14))
        job_dir = scan_storage.scan_upload_root() / str(job.id)
        job_dir.mkdir()
        (job_dir / "0.jpg").write_bytes(b"jpeg")

        self.assertEqual(purge_expired_scan_jobs(self.db), 1)
        self.assertIsNone(self.db.get(ScanJob, job.id))
        self.assertFalse(job_dir.exists())


@unittest.skipUnless(DEPS_AVAILABLE, "SQLAlchemy is not installed")
class ScanQueueDrainTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"SCAN_UPLOAD_DIR": self.temp_dir.name})
        self.env.start()
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        db = self.Session()
        user = User(username="drain-user", hashed_password="x")
        db.add(user)
        db.commit()
        job = ScanJob(
            user_id=user.id,
            status="pending",
            created_at=datetime.datetime.utcnow(),
            updated_at=datetime.datetime.utcnow(),
            expires_at=datetime.datetime.utcnow() + datetime.timedelta(days=14),
        )
        db.add(job)
        db.flush()
        db.add(ScanQueueUserState(user_id=user.id))
        job_dir = scan_storage.scan_upload_root() / str(job.id)
        job_dir.mkdir()
        (job_dir / "scan.jpg").write_bytes(b"safe-jpeg")
        db.add(
            ScanJobItem(
                job_id=job.id,
                user_id=user.id,
                position=0,
                image_path=f"{job.id}/scan.jpg",
                content_type="image/jpeg",
                byte_size=9,
                status="pending",
                resolved=False,
                attempts=0,
                transient_failures=0,
                next_attempt_at=datetime.datetime.utcnow(),
                created_at=datetime.datetime.utcnow(),
                updated_at=datetime.datetime.utcnow(),
            )
        )
        db.commit()
        self.item_id = db.query(ScanJobItem.id).scalar()
        db.close()

    def tearDown(self):
        self.engine.dispose()
        self.env.stop()
        self.temp_dir.cleanup()

    async def test_drain_uses_processor_and_persists_result(self):
        async def processor(db, user_id, image_bytes, content_type):
            self.assertEqual(image_bytes, b"safe-jpeg")
            return {"recognized": {"name": "Snorlax"}, "matches": [{"id": "card-63"}]}

        with patch("database.SessionLocal", self.Session):
            processed = await scan_queue.drain_scan_queue(max_items=1, processor=processor)

        db = self.Session()
        try:
            item = db.get(ScanJobItem, self.item_id)
            self.assertEqual(processed, 1)
            self.assertEqual(item.status, "done")
            self.assertEqual(item.recognized["name"], "Snorlax")
        finally:
            db.close()


@unittest.skipUnless(DEPS_AVAILABLE, "SQLAlchemy is not installed")
class ScanProcessingConcurrencyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.original_limiter = scan_queue._scan_processing_semaphore
        scan_queue._scan_processing_semaphore = scan_queue._ProcessWideAsyncSemaphore(
            scan_queue.MAX_CONCURRENT_SCAN_PROCESSING
        )

    def tearDown(self):
        scan_queue._scan_processing_semaphore = self.original_limiter

    def _processing_patches(self, sessions):
        def session_factory():
            session = MagicMock()
            sessions.append(session)
            return session

        def leased_items(_db, claim):
            return [
                SimpleNamespace(
                    id=claim.item_id,
                    user_id=1,
                    job_id=10,
                    image_path=f"10/{claim.item_id}.jpg",
                    content_type="image/jpeg",
                )
            ]

        image_path = MagicMock()
        image_path.read_bytes.return_value = b"safe-jpeg"
        return (
            patch("database.SessionLocal", side_effect=session_factory),
            patch("services.scan_queue._leased_items", side_effect=leased_items),
            patch("services.scan_queue.resolve_scan_path", return_value=image_path),
            patch("services.scan_queue.complete_claim", return_value=True),
            patch("services.scan_queue.fail_claim", return_value=True),
        )

    async def test_processing_never_exceeds_three_concurrent_items(self):
        active = 0
        peak = 0
        started = 0
        first_wave_started = asyncio.Event()
        release = asyncio.Event()
        sessions = []

        async def processor(_db, _user_id, _image_bytes, _content_type):
            nonlocal active, peak, started
            active += 1
            started += 1
            peak = max(peak, active)
            if started == scan_queue.MAX_CONCURRENT_SCAN_PROCESSING:
                first_wave_started.set()
            try:
                await release.wait()
                return {"recognized": {}, "matches": []}
            finally:
                active -= 1

        claims = [
            ClaimedScanItem(item_id=item_id, lease_token=f"lease-{item_id}")
            for item_id in range(1, 7)
        ]
        patches = self._processing_patches(sessions)
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            tasks = [
                asyncio.create_task(
                    scan_queue.process_claimed_scan_item(claim, processor=processor)
                )
                for claim in claims
            ]
            await asyncio.wait_for(first_wave_started.wait(), timeout=1)
            await asyncio.sleep(0.05)
            self.assertEqual(started, scan_queue.MAX_CONCURRENT_SCAN_PROCESSING)
            self.assertEqual(peak, scan_queue.MAX_CONCURRENT_SCAN_PROCESSING)
            release.set()
            await asyncio.gather(*tasks)

        self.assertEqual(started, len(claims))
        self.assertTrue(all(session.close.call_count == 1 for session in sessions))

    async def test_cancelled_processing_releases_its_slot(self):
        started_ids = []
        first_wave_started = asyncio.Event()
        replacement_started = asyncio.Event()
        release = asyncio.Event()
        sessions = []

        async def processor(db, _user_id, _image_bytes, _content_type):
            item_id = db._scan_item_id
            started_ids.append(item_id)
            if len(started_ids) == scan_queue.MAX_CONCURRENT_SCAN_PROCESSING:
                first_wave_started.set()
            if item_id == 4:
                replacement_started.set()
            await release.wait()
            return {"recognized": {}, "matches": []}

        patches = self._processing_patches(sessions)

        def identified_session_factory():
            session = MagicMock()
            sessions.append(session)
            session._scan_item_id = len(sessions)
            return session

        claims = [
            ClaimedScanItem(item_id=item_id, lease_token=f"lease-{item_id}")
            for item_id in range(1, 5)
        ]
        with (
            patch("database.SessionLocal", side_effect=identified_session_factory),
            patches[1],
            patches[2],
            patches[3],
            patches[4],
        ):
            tasks = [
                asyncio.create_task(
                    scan_queue.process_claimed_scan_item(claim, processor=processor)
                )
                for claim in claims
            ]
            await asyncio.wait_for(first_wave_started.wait(), timeout=1)
            tasks[0].cancel()
            with self.assertRaises(asyncio.CancelledError):
                await tasks[0]
            await asyncio.wait_for(replacement_started.wait(), timeout=1)
            release.set()
            await asyncio.gather(*tasks[1:])

        self.assertEqual(started_ids, [1, 2, 3, 4])
        self.assertTrue(all(session.close.call_count == 1 for session in sessions))

    async def test_failed_processing_releases_slots_for_waiting_items(self):
        first_wave = 0
        first_wave_started = asyncio.Event()
        release_failures = asyncio.Event()
        replacement_started = asyncio.Event()
        sessions = []

        async def processor(db, _user_id, _image_bytes, _content_type):
            nonlocal first_wave
            item_id = db._scan_item_id
            if item_id <= scan_queue.MAX_CONCURRENT_SCAN_PROCESSING:
                first_wave += 1
                if first_wave == scan_queue.MAX_CONCURRENT_SCAN_PROCESSING:
                    first_wave_started.set()
                await release_failures.wait()
                raise scan_queue.TransientScanError("provider unavailable")
            replacement_started.set()
            return {"recognized": {}, "matches": []}

        def identified_session_factory():
            session = MagicMock()
            sessions.append(session)
            session._scan_item_id = len(sessions)
            return session

        claims = [
            ClaimedScanItem(item_id=item_id, lease_token=f"lease-{item_id}")
            for item_id in range(1, 5)
        ]
        patches = self._processing_patches(sessions)
        with (
            patch("database.SessionLocal", side_effect=identified_session_factory),
            patches[1],
            patches[2],
            patches[3] as complete,
            patches[4] as fail,
        ):
            tasks = [
                asyncio.create_task(
                    scan_queue.process_claimed_scan_item(claim, processor=processor)
                )
                for claim in claims
            ]
            await asyncio.wait_for(first_wave_started.wait(), timeout=1)
            self.assertFalse(replacement_started.is_set())
            release_failures.set()
            await asyncio.wait_for(replacement_started.wait(), timeout=1)
            await asyncio.gather(*tasks)

        self.assertEqual(fail.call_count, scan_queue.MAX_CONCURRENT_SCAN_PROCESSING)
        self.assertEqual(complete.call_count, 1)
        self.assertTrue(all(session.close.call_count == 1 for session in sessions))

    async def test_limiter_is_safe_across_scheduler_and_web_event_loops(self):
        limiter = scan_queue._ProcessWideAsyncSemaphore(1)
        first_entered = threading.Event()
        release_first = threading.Event()
        second_entered = asyncio.Event()

        def run_first_loop():
            async def hold_slot():
                async with limiter:
                    first_entered.set()
                    while not release_first.is_set():
                        await asyncio.sleep(0.01)

            asyncio.run(hold_slot())

        thread = threading.Thread(target=run_first_loop, daemon=True)
        thread.start()
        try:
            self.assertTrue(first_entered.wait(timeout=1))

            async def use_second_loop():
                async with limiter:
                    second_entered.set()

            task = asyncio.create_task(use_second_loop())
            await asyncio.sleep(0.05)
            self.assertFalse(second_entered.is_set())
            release_first.set()
            await asyncio.wait_for(task, timeout=1)
        finally:
            release_first.set()
            await asyncio.to_thread(thread.join, 1)

        self.assertTrue(second_entered.is_set())
        self.assertFalse(thread.is_alive())


@unittest.skipUnless(DEPS_AVAILABLE, "SQLAlchemy is not installed")
class CompositeProcessorTests(unittest.IsolatedAsyncioTestCase):
    async def test_partial_cache_skips_composite_and_only_requeues_missing_position(self):
        user = User(id=7, username="owner", hashed_password="x", is_active=True)
        db = MagicMock()
        db.get.return_value = user
        provider = MagicMock()
        provider.name = "openai"
        provider.model.return_value = "vision-model"
        provider.credential.return_value = ""
        provider.requires_credential.return_value = False
        recognize = AsyncMock()
        matcher = AsyncMock(side_effect=[
            {
                "recognized": {"name": "Pikachu"},
                "matches": [{"id": "card-25"}],
                "_identity_confident": True,
            },
            {
                "recognized": {"name": "Eevee"},
                "matches": [{"id": "card-133"}],
                "_identity_confident": True,
            },
        ])
        cached = {
            10: {"name": "Pikachu", "number_local": "25", "language": "en"},
            12: {"name": "Eevee", "number_local": "133", "language": "en"},
        }

        with patch(
            "services.scan_providers.get_provider", return_value=provider
        ), patch(
            "services.scan_providers.require_scanner_capability_mode",
            return_value="full",
        ), patch(
            "services.scan_providers.resolve_scanner_request_timeout",
            return_value=30,
        ), patch(
            "services.scan_trace.create_scan_trace", return_value=MagicMock()
        ), patch(
            "services.scan_queue._load_recognition_cache", return_value=cached
        ), patch(
            "api.recognize.recognize_composite_card_info", new=recognize
        ), patch(
            "api.recognize.match_composite_card_info", new=matcher
        ):
            results = await scan_queue.default_composite_processor(
                db,
                user.id,
                [b"first", b"second", b"third"],
                ["image/jpeg"] * 3,
                item_ids=[10, 11, 12],
                lease_token="lease",
                recognition_cache_item_ids=[10, 12],
            )

        recognize.assert_not_awaited()
        self.assertEqual(results[0]["matches"][0]["id"], "card-25")
        self.assertIsNone(results[1])
        self.assertEqual(results[2]["matches"][0]["id"], "card-133")
        self.assertEqual(matcher.await_count, 2)

    async def test_only_confident_metadata_matches_are_accepted_from_composite(self):
        from PIL import Image
        import io

        def image_bytes(color):
            output = io.BytesIO()
            Image.new("RGB", (100, 140), color).save(output, format="JPEG")
            return output.getvalue()

        db = MagicMock()
        db.get.return_value = User(id=1, username="composite-owner", hashed_password="x", is_active=True)
        composite_info = {
            0: {"name": "Pikachu", "number_local": "25", "language": "en"},
            1: {"name": None, "number_local": "4", "language": "en"},
            2: {"name": "Eevee", "number_local": "133", "language": "en"},
            3: {"name": "Jigglypuff", "artist": "Kagemaru Himeno", "hp": "60", "language": "ja"},
        }
        matched = [
            {
                "recognized": composite_info[0],
                "matches": [{"id": "card-25"}],
                "_number_match_count": 1,
                "_identity_confident": True,
            },
            {
                "recognized": composite_info[2],
                "matches": [{"id": "wrong-number"}],
                "_number_match_count": 0,
                "_identity_confident": False,
            },
            {
                "recognized": composite_info[3],
                "matches": [{"id": "card-jigglypuff"}],
                "_number_match_count": 0,
                "_identity_confident": True,
            },
        ]

        matcher = AsyncMock(side_effect=matched)
        source_images = [
            image_bytes("red"),
            image_bytes("blue"),
            image_bytes("green"),
            image_bytes("yellow"),
        ]
        with (
            patch(
                "services.scan_providers.get_provider",
                return_value=ScanProvider("gemini", "gemini-flash-latest"),
            ),
            patch("api.recognize.get_gemini_key", return_value="secret-key"),
            patch(
                "api.recognize.recognize_composite_card_info",
                new=AsyncMock(return_value=composite_info),
            ),
            patch("api.recognize.match_composite_card_info", new=matcher),
        ):
            results = await scan_queue.default_composite_processor(
                db,
                1,
                source_images,
                ["image/jpeg"] * 4,
            )

        self.assertEqual(results[0]["matches"][0]["id"], "card-25")
        self.assertEqual(results[1:3], [None, None])
        self.assertEqual(results[3]["matches"][0]["id"], "card-jigglypuff")
        self.assertEqual(matcher.await_count, 3)
        self.assertEqual(
            [call.kwargs["photo_bytes"] for call in matcher.await_args_list],
            [source_images[0], source_images[2], source_images[3]],
        )

    async def test_composite_uses_the_owners_provider_specific_timeout(self):
        user = User(id=7, username="owner", hashed_password="x", is_active=True)
        db = MagicMock()
        db.get.return_value = user
        provider = MagicMock()
        provider.name = "openai"
        provider.model.return_value = "vision-model"
        provider.credential.return_value = ""
        provider.requires_credential.return_value = False
        provider.rate_limit_scope.return_value = unittest.mock.MagicMock(
            __enter__=MagicMock(return_value=None),
            __exit__=MagicMock(return_value=False),
        )
        recognize = AsyncMock(return_value={})

        with patch(
            "services.scan_providers.get_provider", return_value=provider
        ), patch(
            "services.scan_providers.require_scanner_capability_mode",
            return_value="full",
        ), patch(
            "services.scan_providers.resolve_scanner_request_timeout",
            return_value=120,
        ) as resolver, patch(
            "services.scan_trace.create_scan_trace"
        ) as create_trace, patch(
            "services.card_composite.build_composite", return_value=b"composite"
        ), patch(
            "api.recognize.recognize_composite_card_info", new=recognize
        ):
            create_trace.return_value = MagicMock()
            result = await scan_queue.default_composite_processor(
                db,
                user.id,
                [b"first", b"second"],
                ["image/jpeg", "image/jpeg"],
            )

        self.assertEqual(result, [None, None])
        resolver.assert_called_once_with(db, user.id, "openai")
        self.assertEqual(
            recognize.await_args.kwargs["request_timeout_seconds"], 120
        )


if __name__ == "__main__":
    unittest.main()
