"""Opt-in lock/cleanup acceptance against an isolated PostgreSQL database."""
import datetime
import os
import unittest
from unittest.mock import patch

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from models import SyncLog
from services.scheduler import mark_orphaned_full_sync_rows_failed
from services.sync_service import _full_sync_lock, perform_full_sync


@unittest.skipUnless(os.environ.get("POKECOLLECTOR_PREFLIGHT_TEST_DATABASE_URL"), "isolated PostgreSQL URL not provided")
class FullSyncCleanupPostgresTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(os.environ["POKECOLLECTOR_PREFLIGHT_TEST_DATABASE_URL"])
        self.assertEqual(self.engine.dialect.name, "postgresql")
        SyncLog.__table__.create(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        with self.Session() as db:
            db.add(SyncLog(sync_type="full", status="running", started_at=datetime.datetime.utcnow() - datetime.timedelta(hours=7)))
            db.commit()

    def tearDown(self):
        SyncLog.__table__.drop(self.engine)
        self.engine.dispose()

    def test_active_worker_survives_cleanup_then_abandoned_row_is_recovered(self):
        # Dedicated execution connection is the real application's lock protocol.
        with self.Session() as worker, self.Session() as cleanup:
            with _full_sync_lock(worker) as owned:
                self.assertTrue(owned)
                worker.commit()  # A full sync commits repeatedly without releasing ownership.
                self.assertEqual(mark_orphaned_full_sync_rows_failed(cleanup), 0)
                row = cleanup.query(SyncLog).one()
                self.assertEqual((row.status, row.finished_at, row.error_message), ("running", None, None))
            self.assertEqual(mark_orphaned_full_sync_rows_failed(cleanup), 1)
            row = cleanup.query(SyncLog).one()
            self.assertEqual(row.status, "error")
            self.assertIsNotNone(row.finished_at)

    def test_cleanup_holds_execution_lock_through_commit(self):
        with self.Session() as cleanup, self.Session() as contender:
            commit = cleanup.commit
            observations = []

            def commit_while_another_worker_tries_to_start():
                observations.append(perform_full_sync(contender)["status"])
                commit()

            with patch.object(cleanup, "commit", side_effect=commit_while_another_worker_tries_to_start), patch(
                "services.sync_service._perform_full_sync_locked"
            ) as provider_work:
                self.assertEqual(mark_orphaned_full_sync_rows_failed(cleanup), 1)
                provider_work.assert_not_called()
            self.assertEqual(observations, ["skipped"])
            with _full_sync_lock(contender) as owned:
                self.assertTrue(owned)

    def test_cleanup_failure_releases_lock_without_falsifying_history(self):
        with self.Session() as cleanup:
            with patch.object(cleanup, "commit", side_effect=RuntimeError("write failed")):
                with self.assertRaisesRegex(RuntimeError, "write failed"):
                    mark_orphaned_full_sync_rows_failed(cleanup)
            cleanup.rollback()
        with self.Session() as observer:
            self.assertEqual(observer.query(SyncLog).one().status, "running")
            with _full_sync_lock(observer) as owned:
                self.assertTrue(owned)

    def test_legacy_null_type_is_recovered_but_price_and_recent_rows_are_preserved(self):
        with self.engine.begin() as conn:
            conn.execute(text("UPDATE sync_log SET sync_type = NULL"))
        with self.Session() as db:
            now = datetime.datetime.utcnow()
            db.add_all([
                SyncLog(sync_type="price", status="running", started_at=now - datetime.timedelta(days=3)),
                SyncLog(sync_type="full", status="running", started_at=now),
            ])
            db.commit()
            self.assertEqual(mark_orphaned_full_sync_rows_failed(db), 1)
            rows = {row.sync_type: row.status for row in db.query(SyncLog).all()}
            self.assertEqual(rows, {None: "error", "price": "running", "full": "running"})
