import datetime
from contextlib import nullcontext
import unittest
from unittest.mock import patch

try:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from database import Base
    from models import SyncLog
    import services.scheduler as scheduler_module

    DEPS = True
except ModuleNotFoundError:
    DEPS = False

UTC = datetime.timezone.utc


def _naive_utc(aware: datetime.datetime) -> datetime.datetime:
    return aware.astimezone(UTC).replace(tzinfo=None)


class _CapturingScheduler:
    """Minimal stand-in for the module-level APScheduler instance."""

    running = False

    def __init__(self):
        self.jobs = {}
        self.calls = []
        self.started = False

    def add_job(self, func, trigger=None, **options):
        self.jobs[options.get("id")] = {"func": func, "trigger": trigger, **options}

    def reschedule_job(self, job_id, **options):
        self.calls.append(("reschedule", job_id, options))

    def modify_job(self, job_id, **options):
        self.calls.append(("modify", job_id, options))

    def start(self):
        self.started = True


@unittest.skipUnless(DEPS, "SQLAlchemy/APScheduler not installed in this environment")
class FullSyncCadenceTests(unittest.TestCase):
    """The full-sync cadence is persisted in sync_log, not derived from uptime.

    A restart must not postpone a due sync, a recent successful sync must still
    postpone the next one. History cleanup additionally requires exclusive
    execution ownership, not merely an old timestamp.
    """

    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            poolclass=StaticPool,
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False)
        self.now = datetime.datetime.now(UTC)

    def tearDown(self):
        self.engine.dispose()

    def _seed_full_sync(self, *, status, started_at, finished_at=None, sync_type="full"):
        db = self.Session()
        try:
            db.add(
                SyncLog(
                    sync_type=sync_type,
                    status=status,
                    started_at=started_at,
                    finished_at=finished_at,
                )
            )
            db.commit()
        finally:
            db.close()

    def _run_wrapper(self, run_result=None):
        run_result = run_result or {"status": "success"}
        with patch("database.SessionLocal", self.Session), patch.object(
            scheduler_module, "_get_full_sync_interval_days", return_value=5
        ), patch.object(
            scheduler_module, "run_full_sync", return_value=run_result
        ) as run_full_sync:
            result = scheduler_module.run_scheduled_full_sync()
        return result, run_full_sync

    # --- next-run computation -------------------------------------------------

    def test_past_interval_is_due_soon(self):
        last_success = _naive_utc(self.now) - datetime.timedelta(days=10)

        next_run = scheduler_module.next_full_sync_run_time(self.now, 5, last_success)

        self.assertEqual(next_run, self.now + scheduler_module.STARTUP_FULL_SYNC_DELAY)
        self.assertGreater(next_run, self.now)

    def test_recent_success_postpones_next_run(self):
        last_success = _naive_utc(self.now) - datetime.timedelta(days=1)

        next_run = scheduler_module.next_full_sync_run_time(self.now, 5, last_success)

        expected = (last_success + datetime.timedelta(days=5)).replace(tzinfo=UTC)
        self.assertEqual(next_run, expected)
        self.assertGreater(next_run, self.now + datetime.timedelta(days=3))

    def test_no_history_runs_soon_after_startup(self):
        next_run = scheduler_module.next_full_sync_run_time(self.now, 5, None)

        self.assertEqual(next_run, self.now + scheduler_module.STARTUP_FULL_SYNC_DELAY)

    def test_last_success_reads_only_successful_full_rows(self):
        db = self.Session()
        try:
            now = _naive_utc(self.now)
            db.add_all(
                [
                    SyncLog(
                        sync_type="full",
                        status="success",
                        started_at=now - datetime.timedelta(days=9),
                        finished_at=now - datetime.timedelta(days=9),
                    ),
                    SyncLog(
                        sync_type="full",
                        status="success",
                        started_at=now - datetime.timedelta(days=4),
                        finished_at=now - datetime.timedelta(days=4),
                    ),
                    SyncLog(
                        sync_type="full",
                        status="error",
                        started_at=now - datetime.timedelta(days=1),
                        finished_at=now - datetime.timedelta(days=1),
                    ),
                    SyncLog(
                        sync_type="price",
                        status="success",
                        started_at=now - datetime.timedelta(hours=2),
                        finished_at=now - datetime.timedelta(hours=2),
                    ),
                ]
            )
            db.commit()

            last_success = scheduler_module.last_successful_full_sync_finished_at(db)

            self.assertEqual(last_success, now - datetime.timedelta(days=4))
        finally:
            db.close()

    # --- scheduler-only wrapper ----------------------------------------------

    def test_history_session_failure_retries_without_starting_sync(self):
        fake = _CapturingScheduler()
        fake.running = True
        before = datetime.datetime.now(UTC)
        with patch("database.SessionLocal", side_effect=RuntimeError("database unavailable")), patch.object(
            scheduler_module, "scheduler", fake
        ), patch.object(
            scheduler_module, "_get_full_sync_interval_days", return_value=5
        ), patch.object(scheduler_module, "run_full_sync") as sync, self.assertLogs(
            scheduler_module.logger, level="WARNING"
        ):
            result = scheduler_module.run_scheduled_full_sync()
        after = datetime.datetime.now(UTC)

        self.assertEqual(result["status"], "error")
        sync.assert_not_called()
        next_run = fake.calls[-1][2]["next_run_time"]
        self.assertGreaterEqual(next_run, before + scheduler_module.FULL_SYNC_RETRY_DELAY)
        self.assertLessEqual(next_run, after + scheduler_module.FULL_SYNC_RETRY_DELAY)

    def test_worker_session_failure_retries_after_history_read_succeeds(self):
        fake = _CapturingScheduler()
        fake.running = True
        sessions = [self.Session(), RuntimeError("worker session unavailable"), self.Session()]
        with patch("database.SessionLocal", side_effect=sessions), patch.object(
            scheduler_module, "scheduler", fake
        ), patch.object(
            scheduler_module, "_get_full_sync_interval_days", return_value=5
        ), self.assertLogs(scheduler_module.logger, level="ERROR"):
            result = scheduler_module.run_scheduled_full_sync()
        self.assertEqual(result["status"], "error")
        self.assertEqual(fake.calls[-1][0:2], ("modify", "full_sync_job"))
        self.assertLessEqual(fake.calls[-1][2]["next_run_time"], datetime.datetime.now(UTC) + scheduler_module.FULL_SYNC_RETRY_DELAY)

    def test_scheduled_wrapper_skips_after_recent_success(self):
        now = _naive_utc(self.now)
        self._seed_full_sync(
            status="success",
            started_at=now - datetime.timedelta(days=1, hours=1),
            finished_at=now - datetime.timedelta(days=1),
        )

        result, run_full_sync = self._run_wrapper()

        self.assertEqual(result["status"], "not-due")
        self.assertIn("last successful full sync", result["reason"])
        run_full_sync.assert_not_called()

    def test_scheduled_wrapper_runs_when_interval_elapsed(self):
        now = _naive_utc(self.now)
        self._seed_full_sync(
            status="success",
            started_at=now - datetime.timedelta(days=6),
            finished_at=now - datetime.timedelta(days=6),
        )

        result, run_full_sync = self._run_wrapper({"status": "success"})

        self.assertEqual(result, {"status": "success"})
        run_full_sync.assert_called_once_with()

    def test_scheduled_wrapper_runs_without_history(self):
        result, run_full_sync = self._run_wrapper({"status": "success"})

        self.assertEqual(result, {"status": "success"})
        run_full_sync.assert_called_once_with()

    def test_failed_sync_does_not_reset_the_cadence(self):
        now = _naive_utc(self.now)
        self._seed_full_sync(
            status="error",
            started_at=now - datetime.timedelta(days=7),
            finished_at=now - datetime.timedelta(days=7),
        )

        _, run_full_sync = self._run_wrapper({"status": "success"})

        run_full_sync.assert_called_once_with()

    # --- startup registration -------------------------------------------------

    def test_real_dispatch_retries_failure_then_anchors_to_successful_finish(self):
        import threading
        import time
        from apscheduler.events import EVENT_JOB_EXECUTED, EVENT_JOB_ERROR
        from apscheduler.schedulers.background import BackgroundScheduler
        from apscheduler.triggers.interval import IntervalTrigger

        real = BackgroundScheduler(timezone=UTC)
        completed = threading.Event()
        outcomes = []

        def capture(event):
            outcomes.append(event)
            completed.set()

        def successful_sync(db):
            time.sleep(0.05)  # Finishes after its scheduled start, as a real import does.
            now = datetime.datetime.utcnow()
            db.add(SyncLog(sync_type="full", status="success", started_at=now, finished_at=now))
            db.commit()
            return {"status": "success"}

        real.add_listener(capture, EVENT_JOB_EXECUTED | EVENT_JOB_ERROR)
        try:
            with patch("database.SessionLocal", self.Session), patch.object(
                scheduler_module, "scheduler", real
            ), patch.object(scheduler_module, "_get_full_sync_interval_days", return_value=5), patch(
                "services.sync_service.perform_full_sync", side_effect=RuntimeError("provider unavailable")
            ) as provider, self.assertLogs(scheduler_module.logger, level="ERROR"):
                real.add_job(
                    scheduler_module.run_scheduled_full_sync,
                    trigger=IntervalTrigger(days=5), id="full_sync_job",
                    next_run_time=datetime.datetime.now(UTC) + datetime.timedelta(milliseconds=100),
                    max_instances=1, coalesce=True, misfire_grace_time=3600,
                )
                before = datetime.datetime.now(UTC)
                real.start()
                self.assertTrue(completed.wait(5), "failed scheduled attempt did not finish")
                self.assertIsNone(outcomes[-1].exception)
                self.assertEqual(outcomes[-1].retval["status"], "error")
                retry = real.get_job("full_sync_job").next_run_time
                self.assertGreaterEqual(retry, before + scheduler_module.FULL_SYNC_RETRY_DELAY)
                self.assertLessEqual(retry, datetime.datetime.now(UTC) + scheduler_module.FULL_SYNC_RETRY_DELAY)

                # Dispatch the retry now instead of waiting one hour. All scheduling
                # and re-arming remains real; only the external provider is inert.
                completed.clear()
                provider.side_effect = successful_sync
                real.modify_job("full_sync_job", next_run_time=datetime.datetime.now(UTC) + datetime.timedelta(milliseconds=100))
                self.assertTrue(completed.wait(5), "successful scheduled retry did not finish")
                self.assertIsNone(outcomes[-1].exception)
                self.assertEqual(outcomes[-1].retval["status"], "success")
                with self.Session() as db:
                    finish = scheduler_module.last_successful_full_sync_finished_at(db)
                self.assertEqual(real.get_job("full_sync_job").next_run_time, finish.replace(tzinfo=UTC) + datetime.timedelta(days=5))
                self.assertEqual(provider.call_count, 2)
        finally:
            if real.running:
                real.shutdown(wait=True)

    def test_startup_derives_next_run_from_last_success(self):
        now = _naive_utc(self.now)
        self._seed_full_sync(
            status="success",
            started_at=now - datetime.timedelta(days=1, hours=1),
            finished_at=now - datetime.timedelta(days=1),
        )
        fake_scheduler = _CapturingScheduler()

        with patch("database.SessionLocal", self.Session), patch.object(
            scheduler_module, "scheduler", fake_scheduler
        ), patch.object(
            scheduler_module, "_get_full_sync_interval_days", return_value=5
        ), patch(
            "services.pokedex_backfill.startup_pokedex_backfill_enabled",
            return_value=False,
        ):
            scheduler_module.start_scheduler()

        job = fake_scheduler.jobs["full_sync_job"]
        self.assertIs(job["func"], scheduler_module.run_scheduled_full_sync)
        self.assertEqual(
            job["next_run_time"],
            (now - datetime.timedelta(days=1) + datetime.timedelta(days=5)).replace(tzinfo=UTC),
        )
        self.assertTrue(job["coalesce"])
        self.assertEqual(job["max_instances"], 1)
        self.assertEqual(
            job["misfire_grace_time"], scheduler_module.FULL_SYNC_MISFIRE_GRACE_SECONDS
        )
        self.assertTrue(fake_scheduler.started)

    def test_startup_runs_soon_when_a_sync_is_overdue(self):
        now = _naive_utc(self.now)
        self._seed_full_sync(
            status="success",
            started_at=now - datetime.timedelta(days=30),
            finished_at=now - datetime.timedelta(days=30),
        )
        fake_scheduler = _CapturingScheduler()

        with patch("database.SessionLocal", self.Session), patch.object(
            scheduler_module, "scheduler", fake_scheduler
        ), patch(
            "services.pokedex_backfill.startup_pokedex_backfill_enabled",
            return_value=False,
        ):
            scheduler_module.start_scheduler()

        job = fake_scheduler.jobs["full_sync_job"]
        self.assertLessEqual(
            job["next_run_time"] - datetime.datetime.now(UTC),
            scheduler_module.STARTUP_FULL_SYNC_DELAY,
        )
        self.assertGreater(
            job["next_run_time"], datetime.datetime.now(UTC) - datetime.timedelta(seconds=5)
        )

    # --- re-arming after an attempt ------------------------------------------

    def test_second_cycle_is_not_skipped(self):
        # The interval trigger fires at scheduled + interval, while the due check
        # measures from when the run finished. Re-arming from the finish time is
        # what keeps a run from being skipped every second cycle.
        scheduled_at = self.now
        finished_at = scheduled_at + datetime.timedelta(minutes=20)

        next_run = scheduler_module.next_full_sync_attempt(
            finished_at, 5, finished_at, "success"
        )

        self.assertEqual(next_run, finished_at + datetime.timedelta(days=5))
        due_at = finished_at + datetime.timedelta(days=5)
        self.assertFalse(due_at > next_run, "the re-armed run would be refused as early")

    def test_not_due_attempt_rearms_to_the_due_time(self):
        now = _naive_utc(self.now)
        last_success = now - datetime.timedelta(days=4)

        next_run = scheduler_module.next_full_sync_attempt(
            self.now, 5, last_success, "not-due"
        )

        self.assertEqual(
            next_run,
            (last_success + datetime.timedelta(days=5)).replace(tzinfo=UTC),
        )
        self.assertGreater(next_run, self.now)

    def test_failed_attempt_retries_soon_not_next_interval(self):
        now = _naive_utc(self.now)

        next_run = scheduler_module.next_full_sync_attempt(
            self.now, 5, now - datetime.timedelta(days=30), "error"
        )

        self.assertEqual(next_run, self.now + scheduler_module.FULL_SYNC_RETRY_DELAY)

    def test_wrapper_rearms_the_job_after_a_run(self):
        now = _naive_utc(self.now)
        self._seed_full_sync(
            status="success",
            started_at=now - datetime.timedelta(days=6),
            finished_at=now - datetime.timedelta(days=6),
        )
        fake_scheduler = _CapturingScheduler()
        fake_scheduler.running = True

        with patch("database.SessionLocal", self.Session), patch.object(
            scheduler_module, "scheduler", fake_scheduler
        ), patch.object(
            scheduler_module, "_get_full_sync_interval_days", return_value=5
        ), patch.object(
            scheduler_module, "run_full_sync", return_value={"status": "success"}
        ):
            scheduler_module.run_scheduled_full_sync()

        modify_calls = [call for call in fake_scheduler.calls if call[0] == "modify"]
        self.assertEqual(len(modify_calls), 1)
        self.assertEqual(modify_calls[0][1], "full_sync_job")
        self.assertGreater(
            modify_calls[0][2]["next_run_time"],
            datetime.datetime.now(UTC) + datetime.timedelta(days=4),
        )

    # --- rescheduling ---------------------------------------------------------

    def _reschedule(self, interval_days=5):
        fake_scheduler = _CapturingScheduler()
        fake_scheduler.running = True
        with patch("database.SessionLocal", self.Session), patch.object(
            scheduler_module, "scheduler", fake_scheduler
        ):
            scheduler_module.reschedule_full_sync(interval_days)
        return fake_scheduler.calls

    def test_reschedule_keeps_the_sync_log_anchor(self):
        now = _naive_utc(self.now)
        self._seed_full_sync(
            status="success",
            started_at=now - datetime.timedelta(days=1, hours=1),
            finished_at=now - datetime.timedelta(days=1),
        )

        calls = self._reschedule(5)

        self.assertEqual(calls[0][0], "reschedule")
        self.assertEqual(
            calls[0][2]["trigger"].interval, datetime.timedelta(days=5)
        )
        self.assertEqual(calls[1][0], "modify")
        self.assertEqual(
            calls[1][2]["next_run_time"],
            (now - datetime.timedelta(days=1) + datetime.timedelta(days=5)).replace(tzinfo=UTC),
        )

    def test_reschedule_runs_soon_when_overdue(self):
        now = _naive_utc(self.now)
        self._seed_full_sync(
            status="success",
            started_at=now - datetime.timedelta(days=30),
            finished_at=now - datetime.timedelta(days=30),
        )

        calls = self._reschedule(5)

        next_run_time = calls[1][2]["next_run_time"]
        self.assertLessEqual(
            next_run_time - datetime.datetime.now(UTC),
            scheduler_module.STARTUP_FULL_SYNC_DELAY,
        )

    # --- orphaned rows --------------------------------------------------------

    def _cleanup_with_execution_lock(self, db):
        # Exercise row selection on SQLite; real lock ownership is separately
        # exercised against PostgreSQL in test_full_sync_cadence_postgres.
        with patch("services.sync_service._db_dialect_name", return_value="postgresql"), patch(
            "services.sync_service._full_sync_lock", return_value=nullcontext(True)
        ):
            return scheduler_module.mark_orphaned_full_sync_rows_failed(db)

    def test_cleanup_without_cross_process_lock_leaves_history_unchanged(self):
        self._seed_full_sync(
            status="running",
            started_at=_naive_utc(self.now) - datetime.timedelta(hours=7),
        )
        with self.Session() as db:
            marked = scheduler_module.mark_orphaned_full_sync_rows_failed(db)
            self.assertEqual(marked, 0)
            self.assertEqual(db.query(SyncLog).one().status, "running")

    def test_orphaned_running_row_is_marked_failed(self):
        db = self.Session()
        try:
            old_stated = _naive_utc(self.now) - datetime.timedelta(hours=7)
            db.add(
                SyncLog(
                    sync_type="full",
                    status="running",
                    started_at=old_stated,
                )
            )
            db.commit()

            marked = self._cleanup_with_execution_lock(db)

            self.assertEqual(marked, 1)
            log = db.query(SyncLog).one()
            self.assertEqual(log.status, "error")
            self.assertIsNotNone(log.finished_at)
            self.assertIn("no active full-sync lock owner", log.error_message.lower())
        finally:
            db.close()

    def test_recent_running_row_is_left_alone(self):
        db = self.Session()
        try:
            db.add(
                SyncLog(
                    sync_type="full",
                    status="running",
                    started_at=_naive_utc(self.now) - datetime.timedelta(hours=1),
                )
            )
            db.commit()

            marked = self._cleanup_with_execution_lock(db)

            self.assertEqual(marked, 0)
            self.assertEqual(db.query(SyncLog).one().status, "running")
        finally:
            db.close()

    def test_old_running_price_row_is_not_touched(self):
        db = self.Session()
        try:
            db.add(
                SyncLog(
                    sync_type="price",
                    status="running",
                    started_at=_naive_utc(self.now) - datetime.timedelta(days=3),
                )
            )
            db.commit()

            marked = self._cleanup_with_execution_lock(db)

            self.assertEqual(marked, 0)
            self.assertEqual(db.query(SyncLog).one().status, "running")
        finally:
            db.close()

    def test_legacy_null_sync_type_running_row_is_marked_failed(self):
        db = self.Session()
        try:
            db.add(
                SyncLog(
                    sync_type=None,
                    status="running",
                    started_at=_naive_utc(self.now) - datetime.timedelta(days=2),
                )
            )
            db.commit()

            marked = self._cleanup_with_execution_lock(db)

            self.assertEqual(marked, 1)
            self.assertEqual(db.query(SyncLog).one().status, "error")
        finally:
            db.close()

    def test_orphan_cleanup_makes_the_overlap_guard_permissive(self):
        # The startup cleanup must never block a sync: the row it fails is already
        # outside the overlap guard's window, and a fresh sync still runs.
        from services.sync_service import _full_sync_in_progress

        db = self.Session()
        try:
            db.add(
                SyncLog(
                    sync_type="full",
                    status="running",
                    started_at=_naive_utc(self.now) - datetime.timedelta(hours=7),
                )
            )
            db.commit()
            self.assertFalse(_full_sync_in_progress(db))

            self._cleanup_with_execution_lock(db)

            self.assertFalse(_full_sync_in_progress(db))
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
